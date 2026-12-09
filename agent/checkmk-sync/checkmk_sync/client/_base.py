import ipaddress
import logging
import os
import socket
from urllib.parse import urljoin, urlsplit

import requests

from checkmk_sync.exceptions import CheckMKAPIError
from manus_agent.hostpolicy import address_blocked, host_blocked

logger = logging.getLogger(__name__)


def _check_destination(url: str) -> None:
    """Refuse a CheckMK address the host policy blocks (link-local, metadata, multicast, unspecified).

    Resolved on every request, so a name that starts pointing at such an address later is caught.
    The automation password and the SNMP secrets go to this address. (A name that changes between
    this check and the connection is not covered; that needs a pinned connection.)
    """
    parts = urlsplit(url)
    host = parts.hostname or ""
    if host_blocked(host, loopback_blocked=False):
        raise CheckMKAPIError("Request refused: the CheckMK address is not allowed")
    try:
        found = socket.getaddrinfo(host, parts.port or 443, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise CheckMKAPIError("Request failed: the CheckMK host name does not resolve") from exc
    for entry in found:
        if address_blocked(ipaddress.ip_address(entry[4][0]), loopback=False):
            raise CheckMKAPIError(
                "Request refused: the CheckMK host name resolves to a blocked address"
            )


def _extract_validation_errors(error_data: dict) -> list[str]:
    """Return concise per-field messages from a CheckMK 400 attributes error."""
    messages = []
    attributes = error_data.get("fields", {}).get("attributes", {})
    for field, errors in attributes.items():
        if isinstance(errors, list):
            specific = [e for e in errors if e.startswith("Invalid value for")]
            chosen = specific[0] if specific else (errors[0] if errors else "")
            if chosen:
                messages.append(f"{field}: {chosen}")
        elif isinstance(errors, str):
            messages.append(f"{field}: {errors}")
    return messages


class _CheckMKBase:
    def __init__(
        self,
        host: str,
        site_name: str = "cmk",
        username: str = "automation",
        password: str = "automation",  # noqa: S107 - overridden by every caller
        protocol: str = "http",
        verify_ssl: bool = True,
        timeout: int = 30,
    ):
        self.host = host
        self.site_name = site_name
        self.username = username
        self.password = password
        self.protocol = protocol
        self.verify_ssl = verify_ssl
        self.timeout = timeout

        self.base_url = f"{protocol}://{host}/{site_name}/check_mk/api/1.0"

        self.session = requests.Session()
        self.session.headers.update(
            {
                "Authorization": f"Bearer {username} {password}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            }
        )
        # No proxy or netrc from the process environment (the credentials must go to the configured
        # host only); trust_env=False also ignores REQUESTS_CA_BUNDLE, so a company CA bundle that the
        # entrypoint exported is passed on explicitly.
        self.session.trust_env = False
        self.session.verify = (
            (os.environ.get("REQUESTS_CA_BUNDLE") or True) if verify_ssl else False
        )

        self.logger = logging.getLogger(__name__)

    def _make_request(
        self,
        method: str,
        endpoint: str,
        params: dict = None,
        json_data: dict = None,
        headers: dict = None,
        etag: str = None,
    ) -> requests.Response:
        url = urljoin(self.base_url + "/", endpoint)

        request_headers = self.session.headers.copy()
        if headers:
            request_headers.update(headers)
        if etag:
            request_headers["If-Match"] = etag

        # Payloads are never logged: host attributes can carry SNMP credentials.
        self.logger.debug("CheckMK API request: %s %s", method, url)

        _check_destination(url)
        try:
            response = self.session.request(
                method=method,
                url=url,
                params=params,
                json=json_data,
                headers=request_headers,
                timeout=self.timeout,
                allow_redirects=False,  # a redirect would carry the body (SNMP secrets) elsewhere
            )

            self.logger.debug("CheckMK API response status: %s", response.status_code)

            return response

        except requests.exceptions.RequestException as e:
            self.logger.error("CheckMK request failed: %s", type(e).__name__)
            raise CheckMKAPIError(f"Request failed: {type(e).__name__}") from e

    def _handle_response(self, response: requests.Response, request_body: dict = None) -> dict:
        status = response.status_code
        if status in (200, 201, 204):
            try:
                return response.json() if response.content else {}
            except ValueError as exc:
                self.logger.error("CheckMK answered with invalid JSON (status %s)", status)
                raise CheckMKAPIError(
                    "Invalid JSON response from CheckMK (check that the URL is the server root, "
                    "for example http://host:8080, the site is the OMD site name and the user is "
                    "an automation user)",
                    status_code=status,
                ) from exc
        if 300 <= status < 400:
            # Redirects are not followed (the body carries credentials) and none is expected.
            raise CheckMKAPIError(
                f"CheckMK answered with a redirect (HTTP {status}), which is not followed",
                status_code=status,
            )
        try:
            error_data = response.json() if response.content else {}
        except ValueError:
            error_data = {}
        if not isinstance(error_data, dict):
            error_data = {}
        self.logger.error("CheckMK API error, status %s", status)
        validation_errors = _extract_validation_errors(error_data)
        if validation_errors:
            # Field names at ERROR, the API's text (which can echo a submitted value) at DEBUG.
            names = [message.split(":", 1)[0] for message in validation_errors]
            self.logger.error("CheckMK rejected the attribute(s): %s", ", ".join(names))
            self.logger.debug("CheckMK validation messages: %s", validation_errors)
            error_data["validation_summary"] = validation_errors
        # The message holds status, title and detail only: never the body or the request.
        error_msg = f"API request failed: {status}"
        for key in ("title", "detail", "message"):
            value = error_data.get(key)
            if isinstance(value, str) and value:
                error_msg += f" - {value[:200]}"
                break
        raise CheckMKAPIError(error_msg, status_code=status, response_data=error_data)

    def test_connection(self) -> bool:
        try:
            response = self._make_request("GET", "version")
            return response.status_code == 200
        except CheckMKAPIError:
            return False

    def get_version(self) -> dict:
        response = self._make_request("GET", "version")
        return self._handle_response(response)

    def bulk_operation(self, operations: list[dict]) -> list[dict]:
        results = []
        for operation in operations:
            try:
                op_type = operation.get("type")
                if op_type == "create_host":
                    result = self.create_host(**operation.get("params", {}))
                elif op_type == "update_host":
                    result = self.update_host(**operation.get("params", {}))
                elif op_type == "delete_host":
                    result = self.delete_host(operation.get("params", {}).get("hostname"))
                else:
                    result = {"error": f"Unknown operation type: {op_type}"}
                results.append({"operation": operation, "result": result, "success": True})
            except CheckMKAPIError as e:
                results.append({"operation": operation, "error": str(e), "success": False})
        return results

"""HTTP client for the TTP shim (doc/TTP_INTEGRATION.md).

Used as ``async with TtpShimClient(credentials) as client`` for one step or one test, so there
is nothing to start or stop with the application. What the shim answers comes from running a
template, so it is checked and its error text capped before anyone stores it.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from types import TracebackType
from typing import Any, Self

import httpx

from core.safe_urls import UnsafeURLError, validate_outbound_http_url_async
from core.ssl_config import verify_option
from services.pyats.genie_parse import cap_shim_text
from services.ttp.credentials import TtpCredentials
from services.ttp.errors import TtpAPIError, TtpValidationError

logger = logging.getLogger(__name__)

# The shim kills a parse after 60 s and may hold a request while four others run.
MIN_PARSE_TIMEOUT_SECONDS = 90.0
# What a template returns is entirely its own choice, and it ends up in the memory of the
# worker that holds the device credentials: bound the answer, and each result in it.
MAX_RESPONSE_BYTES = 20 * 1024 * 1024
MAX_PARSED_BYTES = 5 * 1024 * 1024
RESULT_TOO_LARGE = "The TTP result is too large to keep"


class TtpShimClient:
    def __init__(self, credentials: TtpCredentials) -> None:
        self._credentials = credentials
        self._client: httpx.AsyncClient | None = None
        self._base = ""

    async def __aenter__(self) -> Self:
        if not self._credentials.base_url:
            raise TtpValidationError("TTP shim URL is required")
        try:
            self._base = await validate_outbound_http_url_async(self._credentials.base_url)
        except UnsafeURLError as exc:
            raise TtpValidationError(str(exc)) from exc
        self._client = httpx.AsyncClient(
            verify=verify_option(self._credentials.verify_ssl),
            headers={"Authorization": f"Bearer {self._credentials.token}"},
        )
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def info(self) -> dict[str, Any]:
        """Authenticated, so it proves the token as well as the address."""
        return await self._request("GET", "/v1/info", timeout=self._credentials.timeout)

    async def parse(self, template: str, outputs: Sequence[str]) -> list[dict[str, Any]]:
        """One ``{"parsed", "error"}`` per output."""
        answer = await self._request(
            "POST",
            "/v1/parse",
            timeout=max(self._credentials.timeout, MIN_PARSE_TIMEOUT_SECONDS),
            json={"template": template, "outputs": list(outputs)},
        )
        results = answer.get("results")
        if not isinstance(results, list) or len(results) != len(outputs):
            raise TtpAPIError("The TTP shim returned an unexpected answer")
        if not all(isinstance(result, dict) for result in results):
            raise TtpAPIError("The TTP shim returned an unexpected answer")
        return [_checked(result) for result in results]

    async def _request(
        self, method: str, path: str, *, timeout: float, **kwargs: Any
    ) -> dict[str, Any]:
        if self._client is None:
            raise RuntimeError("use TtpShimClient as a context manager")
        try:
            async with self._client.stream(
                method, f"{self._base}{path}", timeout=timeout, **kwargs
            ) as response:
                if response.status_code >= 400:
                    raise TtpAPIError(
                        f"The TTP shim request failed with status {response.status_code}",
                        http_status=response.status_code,
                    )
                body = await _read_capped(response)
        except httpx.TimeoutException as exc:
            raise TtpAPIError("The TTP shim request timed out", code="timeout") from exc
        except httpx.HTTPError as exc:
            logger.warning("TTP shim request failed: %s", type(exc).__name__)
            raise TtpAPIError("The TTP shim could not be reached", code="transport") from exc
        try:
            payload = json.loads(body)
        except ValueError as exc:
            raise TtpAPIError("The TTP shim returned an unexpected answer") from exc
        if not isinstance(payload, dict):
            raise TtpAPIError("The TTP shim returned an unexpected answer")
        return payload


async def _read_capped(response: httpx.Response) -> bytes:
    """The body, read piece by piece (decompressed) and given up above the cap."""
    body = bytearray()
    async for chunk in response.aiter_bytes():
        body.extend(chunk)
        if len(body) > MAX_RESPONSE_BYTES:
            raise TtpAPIError("The TTP shim answer is too large")
    return bytes(body)


def _checked(result: dict[str, Any]) -> dict[str, Any]:
    parsed = result.get("parsed")
    if parsed is not None and len(json.dumps(parsed)) > MAX_PARSED_BYTES:
        return {"parsed": None, "error": RESULT_TOO_LARGE}
    return {"parsed": parsed, "error": cap_shim_text(result.get("error"))}

"""HTTP side of the send-webhook step: URL policy, one request, classified result."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlsplit

import httpx

from core.config import settings as app_settings
from core.outbound_targets import (
    AllowedTargets,
    IPAddress,
    check_connect_target,
    parse_allowed_targets,
)
from core.pinned_http import AddressCheck, build_pinned_client
from core.safe_urls import (
    UnsafeURLError,
    validate_outbound_http_url_async,
    validate_source_transport_async,
)
from models.failure import FailureInfo, FailureKind
from workflow_steps.send_webhook.request_builder import WebhookRequest

MAX_RESPONSE_READ = 16 * 1024
RESPONSE_EXCERPT = 1024

_STATUS_KINDS: dict[int, FailureKind] = {
    400: "bad_request",
    401: "permission_denied",
    403: "permission_denied",
    404: "not_found",
    429: "rate_limited",
}


@dataclass(frozen=True)
class WebhookResult:
    ok: bool
    status: int | None
    excerpt: str
    failure: FailureInfo | None


def _status_failure(status: int) -> FailureInfo:
    kind: FailureKind = _STATUS_KINDS.get(status) or (
        "server_error" if status >= 500 else "bad_request"
    )
    hint = "check_credentials" if status in (401, 403) else "check_request"
    return FailureInfo(
        phase="api",
        kind=kind,
        http_status=status,
        retryable=status == 429 or status >= 500,
        hint="retry_later" if status == 429 or status >= 500 else hint,
    )


def _invalid_url_failure(exc: Exception) -> FailureInfo:
    return FailureInfo(
        phase="config",
        kind="bad_request",
        exception_type=type(exc).__name__,
        hint="check_request",
    )


def _transport_failure(exc: Exception) -> FailureInfo:
    kind: FailureKind = "unknown"
    if isinstance(exc, httpx.TimeoutException):
        kind = "timeout"
    elif isinstance(exc, httpx.ConnectError):
        kind = "tls_error" if "CERTIFICATE" in str(exc).upper() else "refused"
    return FailureInfo(
        phase="api",
        kind=kind,
        retryable=kind in ("timeout", "refused"),
        exception_type=type(exc).__name__,
        hint="check_tls" if kind == "tls_error" else "check_reachability",
    )


@lru_cache(maxsize=8)
def _parsed_targets(entries: tuple[str, ...]) -> AllowedTargets:
    return parse_allowed_targets(entries)


def allowed_targets() -> AllowedTargets:
    """The operator's ``WEBHOOK_ALLOWED_TARGETS`` (empty: no restriction beyond the URL policy)."""
    return _parsed_targets(tuple(getattr(app_settings, "webhook_allowed_targets", ())))


def connect_check() -> AddressCheck:
    """The check the pinned client runs on the addresses it is about to dial."""
    targets = allowed_targets()

    def check(host: str, addresses: Sequence[IPAddress]) -> None:
        check_connect_target(host, addresses, targets)

    return check


def build_client(*, verify_ssl: bool) -> httpx.AsyncClient:
    """The client of one request: resolves, checks and dials the same address (no rebinding)."""
    return build_pinned_client(verify=verify_ssl, check=connect_check())


async def validate_destination(url: str, *, authenticated: bool, verify_ssl: bool) -> None:
    """Apply the outbound URL policy; raises ``ValueError`` (``UnsafeURLError``) on a refusal.

    A request that carries a credential must use https and verified TLS outside development.
    """
    if authenticated:
        await validate_source_transport_async(url, verify_ssl=verify_ssl)
        return
    if not verify_ssl and app_settings.environment != "development":
        raise UnsafeURLError("verify_ssl=false is not allowed outside development")
    await validate_outbound_http_url_async(url)


def endpoint_label(url: str) -> tuple[str, str]:
    """``(host, path)`` of a URL without its query, for logs and the run record."""
    parts = urlsplit(url)
    return parts.netloc, parts.path or "/"


async def _read_excerpt(response: httpx.Response) -> str:
    received = bytearray()
    async for chunk in response.aiter_bytes():
        received.extend(chunk)
        if len(received) >= MAX_RESPONSE_READ:
            break
    return bytes(received[:RESPONSE_EXCERPT]).decode("utf-8", errors="replace")


async def send_request(
    method: str,
    request: WebhookRequest,
    *,
    timeout_seconds: int,
    verify_ssl: bool,
    client: httpx.AsyncClient | None = None,
) -> WebhookResult:
    """Send one request without following redirects; the result never raises on HTTP errors."""
    owned = client or build_client(verify_ssl=verify_ssl)
    try:
        async with owned.stream(
            method,
            request.url,
            headers=request.headers,
            content=request.content,
            timeout=httpx.Timeout(float(timeout_seconds)),
        ) as response:
            excerpt = await _read_excerpt(response)
            status = response.status_code
    except httpx.InvalidURL as exc:
        return WebhookResult(False, None, "", _invalid_url_failure(exc))
    except httpx.HTTPError as exc:
        return WebhookResult(False, None, "", _transport_failure(exc))
    finally:
        if client is None:
            await owned.aclose()
    if 200 <= status < 300:
        return WebhookResult(True, status, excerpt, None)
    return WebhookResult(False, status, excerpt, _status_failure(status))

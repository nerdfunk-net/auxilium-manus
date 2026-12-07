"""TTP shim client errors and their classification (never copies message text)."""

from __future__ import annotations

from models.failure import FailureHint, FailureInfo, FailureKind
from services.network.transport_failure import transport_kind


class TtpError(Exception):
    """``http_status`` and ``code`` (``timeout`` / ``transport``) are the facts behind it."""

    def __init__(
        self, message: str = "", *, http_status: int | None = None, code: str | None = None
    ) -> None:
        super().__init__(message)
        self.http_status = http_status
        self.code = code

    @property
    def failure(self) -> FailureInfo:
        kind = _kind(self)
        return FailureInfo(
            phase="auth" if kind == "auth_failed" else "api",
            kind=kind,
            retryable=kind in ("timeout", "no_route", "server_error"),
            http_status=self.http_status,
            exception_type=type(self).__name__,
            hint=_HINTS.get(kind),
        )


class TtpValidationError(TtpError):
    """The source or the request is not usable."""


class TtpAPIError(TtpError):
    """A request to the shim failed."""


_HINTS: dict[FailureKind, FailureHint] = {
    "timeout": "check_reachability",
    "refused": "check_reachability",
    "dns": "check_hostname",
    "no_route": "check_reachability",
    "tls_error": "check_tls",
    "auth_failed": "check_credentials",
    "bad_request": "check_request",
    "server_error": "check_controller",
}


def _kind(exc: TtpError) -> FailureKind:
    if isinstance(exc, TtpValidationError):
        return "bad_request"
    if exc.code == "timeout":
        return "timeout"
    status = exc.http_status
    if status == 401:
        return "auth_failed"
    if status is not None:
        return "server_error" if status >= 500 else "bad_request"
    return transport_kind(exc) or "unknown"

from __future__ import annotations


class DomainError(Exception):
    """Business error mapped to a 4xx HTTP response by the FastAPI handler."""

    status_code: int = 400

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class NotFoundError(DomainError):
    status_code = 404


class AccessDeniedError(DomainError):
    status_code = 403


class ConflictError(DomainError):
    status_code = 409


class ValidationFailedError(DomainError):
    status_code = 400


class ServiceBusyError(DomainError):
    """A shared resource has no free slot right now; the request may be retried."""

    status_code = 503


class UpstreamTimeoutError(DomainError):
    """A bounded operation ran out of time before it had an answer."""

    status_code = 504


class InvalidFilterInputError(ValidationFailedError, ValueError):
    """A user-supplied inventory filter value is malformed; the message is safe to show.

    Also a ``ValueError`` so callers that already catch the old exception keep working."""

"""Request body size limit that also covers chunked uploads (S15).

A declared ``Content-Length`` above the limit is refused before the app runs. A body without one
(``Transfer-Encoding: chunked``) is counted as the app reads it and refused as soon as it passes the
limit, so the app never buffers more than ``MAX_REQUEST_BODY_BYTES`` plus one chunk. A reverse proxy
should still limit bodies in front of the app (``docker/DOCKER.md``, "Request body size").
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from fastapi import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from core.config import settings

logger = logging.getLogger(__name__)

TOO_LARGE_DETAIL = "Request body too large"


class RequestBodyTooLarge(HTTPException):
    """413 raised from ``receive`` once the streamed body passes the limit.

    An ``HTTPException`` on purpose: FastAPI re-raises it from its body parsing (any other exception
    there becomes a 400 "error parsing the body") and the framework turns it into the 413 response.
    """

    def __init__(self) -> None:
        super().__init__(status_code=413, detail=TOO_LARGE_DETAIL)


def _declared_length(scope: Scope) -> int | None:
    for name, value in scope.get("headers", []):
        if name == b"content-length":
            text = value.decode("latin-1").strip()
            return int(text) if text.isdigit() else None
    return None


class RequestBodyLimitMiddleware:
    """Refuses a request body above the limit, declared or streamed. A limit of 0 disables it."""

    def __init__(
        self, app: ASGIApp, get_limit: Callable[[], int] = lambda: settings.max_request_body_bytes
    ) -> None:
        self.app = app
        self._get_limit = get_limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        limit = self._get_limit() if scope["type"] == "http" else 0
        if not limit:
            await self.app(scope, receive, send)
            return

        declared = _declared_length(scope)
        if declared is not None and declared > limit:
            await JSONResponse(status_code=413, content={"detail": TOO_LARGE_DETAIL})(
                scope, receive, send
            )
            return

        received = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    logger.warning(
                        "Request body over the limit of %s bytes refused (path=%s)",
                        limit,
                        scope.get("path"),
                    )
                    raise RequestBodyTooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except RequestBodyTooLarge:
            # Raised outside the framework's exception handling (nothing answered yet).
            if response_started:
                raise
            await JSONResponse(status_code=413, content={"detail": TOO_LARGE_DETAIL})(
                scope, receive, send
            )

"""TTP HTTP shim: parse text with a TTP template, away from the application."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from importlib.metadata import version

from fastapi import Depends, FastAPI, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.auth import require_bearer_token
from app.config import get_settings
from app.runner import run_parse
from app.worker import no_dump

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

MAX_TEMPLATE_CHARS = 256_000
MAX_OUTPUTS = 100
MAX_OUTPUT_CHARS = 5_000_000
MAX_BODY_BYTES = 25 * 1024 * 1024
TOO_LARGE = "Output too large"


class ParseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template: str = Field(min_length=1, max_length=MAX_TEMPLATE_CHARS)
    outputs: list[str] = Field(min_length=1, max_length=MAX_OUTPUTS)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    no_dump()  # a template process must not read the token out of this one
    app.state.slots = asyncio.Semaphore(settings.max_concurrent_jobs)
    logger.info("TTP shim started (max_concurrent_jobs=%s)", settings.max_concurrent_jobs)
    yield


# No interactive docs / schema: the shim is an internal service with one client.
app = FastAPI(
    title="TTP Shim", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
)


@app.middleware("http")
async def limit_body(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    length = request.headers.get("content-length", "")
    if request.method == "POST" and not (length.isdigit() and int(length) <= MAX_BODY_BYTES):
        return Response(status_code=status.HTTP_413_CONTENT_TOO_LARGE)
    return await call_next(request)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.get("/v1/info", dependencies=[Depends(require_bearer_token)])
async def info() -> dict:
    """Authenticated: the application's test-connection checks the token with it."""
    return {"status": "ok", "ttp_version": version("ttp")}


@app.post("/v1/parse", dependencies=[Depends(require_bearer_token)])
async def parse(body: ParseRequest, request: Request) -> dict:
    fitting = [output for output in body.outputs if len(output) <= MAX_OUTPUT_CHARS]
    parsed: list[dict] = []
    if fitting:
        async with request.app.state.slots:
            parsed = await run_parse(
                body.template, fitting, timeout=get_settings().job_timeout_seconds
            )
    answers = iter(parsed)
    return {
        "results": [
            next(answers)
            if len(output) <= MAX_OUTPUT_CHARS
            else {"parsed": None, "error": TOO_LARGE}
            for output in body.outputs
        ]
    }

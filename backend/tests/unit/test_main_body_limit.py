"""Request bodies that declare an oversize Content-Length get a 413 (S15)."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel

import main
from core.body_limit import RequestBodyLimitMiddleware
from core.config import settings

# Not used as a context manager: that would run the app lifespan, which connects to
# PostgreSQL. The body-limit middleware runs without it, so these stay pure unit tests.


def test_declared_oversize_body_413(monkeypatch) -> None:
    monkeypatch.setattr(settings, "max_request_body_bytes", 100)
    client = TestClient(main.app)
    response = client.post(
        "/definitely-not-a-route", content=b"x" * 101, headers={"content-length": "101"}
    )
    assert response.status_code == 413
    assert response.json() == {"detail": "Request body too large"}


def test_body_at_the_limit_is_not_rejected(monkeypatch) -> None:
    monkeypatch.setattr(settings, "max_request_body_bytes", 100)
    client = TestClient(main.app)
    response = client.post("/definitely-not-a-route", content=b"x" * 100)
    assert response.status_code != 413


def test_limit_zero_disables(monkeypatch) -> None:
    monkeypatch.setattr(settings, "max_request_body_bytes", 0)
    client = TestClient(main.app)
    response = client.post("/definitely-not-a-route", content=b"x" * 5000)
    assert response.status_code != 413


# --- streamed (chunked) bodies: the limit counts bytes as the app reads them ------------------


def _chunks(total: int, size: int = 40):
    sent = 0
    while sent < total:
        piece = min(size, total - sent)
        sent += piece
        yield b"x" * piece


class Payload(BaseModel):
    text: str


def _echo_app(monkeypatch, limit: int):
    """A small app behind the real middleware; the routes read the body the way real ones do."""
    monkeypatch.setattr(settings, "max_request_body_bytes", limit)
    seen = {"calls": 0}
    app = FastAPI()
    app.add_middleware(RequestBodyLimitMiddleware)

    @app.post("/raw")
    async def raw(request: Request) -> dict:
        seen["calls"] += 1
        return {"bytes": len(await request.body())}

    @app.post("/json")
    async def json_body(payload: Payload) -> dict:
        seen["calls"] += 1
        return {"length": len(payload.text)}

    return TestClient(app), seen


def test_chunked_oversize_body_413(monkeypatch) -> None:
    client, _ = _echo_app(monkeypatch, 100)
    response = client.post("/raw", content=_chunks(250))
    assert response.status_code == 413
    assert response.json() == {"detail": "Request body too large"}


def test_chunked_oversize_json_body_is_413_not_400(monkeypatch) -> None:
    client, seen = _echo_app(monkeypatch, 100)
    body = b'{"text": "' + b"x" * 300 + b'"}'

    def stream():
        for i in range(0, len(body), 50):
            yield body[i : i + 50]

    response = client.post("/json", content=stream(), headers={"content-type": "application/json"})
    assert response.status_code == 413
    assert seen["calls"] == 0


def test_chunked_body_at_the_limit_passes(monkeypatch) -> None:
    client, _ = _echo_app(monkeypatch, 100)
    response = client.post("/raw", content=_chunks(100))
    assert response.status_code == 200
    assert response.json() == {"bytes": 100}


def test_declared_oversize_never_reaches_the_app(monkeypatch) -> None:
    client, seen = _echo_app(monkeypatch, 100)
    response = client.post("/raw", content=b"x" * 101)
    assert response.status_code == 413
    assert seen["calls"] == 0


def test_chunked_body_is_unlimited_when_the_limit_is_zero(monkeypatch) -> None:
    client, _ = _echo_app(monkeypatch, 0)
    response = client.post("/raw", content=_chunks(5000))
    assert response.status_code == 200
    assert response.json() == {"bytes": 5000}


def test_the_app_installs_the_middleware() -> None:
    assert any(m.cls is RequestBodyLimitMiddleware for m in main.app.user_middleware)

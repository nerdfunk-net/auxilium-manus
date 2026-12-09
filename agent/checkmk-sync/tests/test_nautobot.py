from __future__ import annotations

import socket

import pytest
from aiohttp import web

from manus_agent.checkmk_config import NautobotSettings
from manus_agent.nautobot import (
    DeviceNotFoundError,
    NautobotError,
    fetch_device,
    validate_device_id,
)

UUID = "7c2e0c1e-3b0e-4b0f-9d5e-1c1b0c1d2e3f"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def serve(handler):
    app = web.Application()
    app.router.add_post("/api/graphql/", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    return runner, NautobotSettings(f"http://127.0.0.1:{port}", "tok-secret", True, 3)


async def run(handler):
    runner, settings = await serve(handler)
    try:
        return await fetch_device(
            settings, "query ($deviceId: ID!) { device(id: $deviceId) { id } }", UUID
        )
    finally:
        await runner.cleanup()


def test_validate_device_id() -> None:
    assert validate_device_id(UUID.upper()) == UUID
    for bad in ("x", 1, None, ""):
        with pytest.raises(ValueError):
            validate_device_id(bad)


async def test_returns_the_device_and_sends_token_and_variable() -> None:
    seen = {}

    async def handler(request):
        seen["auth"] = request.headers["Authorization"]
        seen["body"] = await request.json()
        return web.json_response({"data": {"device": {"id": UUID}}})

    assert await run(handler) == {"id": UUID}
    assert seen["auth"] == "Token tok-secret"
    assert seen["body"]["variables"] == {"deviceId": UUID} and UUID not in seen["body"]["query"]


async def test_unknown_device() -> None:
    async def handler(request):
        return web.json_response({"data": {"device": None}})

    with pytest.raises(DeviceNotFoundError):
        await run(handler)


@pytest.mark.parametrize(
    "respond",
    [
        lambda: web.json_response(
            {"errors": [{"message": "tok-secret leaked?"}], "data": {"device": {}}}
        ),
        lambda: web.json_response({"data": {"device": "x"}}),
        lambda: web.json_response([1]),
        lambda: web.Response(status=500, text="tok-secret"),
        lambda: web.Response(text="not json"),
        lambda: web.Response(status=302, headers={"Location": "http://evil.test/"}),
    ],
)
async def test_failures_are_fixed_texts(respond) -> None:
    async def handler(request):
        return respond()

    with pytest.raises(NautobotError) as info:
        await run(handler)
    assert "tok-secret" not in str(info.value)


async def test_unreachable_nautobot() -> None:
    settings = NautobotSettings(f"http://127.0.0.1:{free_port()}", "t", True, 2)
    with pytest.raises(NautobotError, match="could not be reached"):
        await fetch_device(settings, "q", UUID)

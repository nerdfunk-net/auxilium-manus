"""The pinned client resolves once, checks those addresses and dials one of them."""

from __future__ import annotations

import asyncio
import ipaddress
from unittest.mock import AsyncMock, patch

import httpcore
import pytest

from core import pinned_http
from core.pinned_http import PinnedBackend, build_pinned_client
from core.safe_urls import UnsafeURLError


def _ips(*values: str):
    return [ipaddress.ip_address(value) for value in values]


class FakeInner:
    def __init__(self, fail_on: set[str] = frozenset()):
        self.dialled: list[str] = []
        self._fail_on = fail_on

    async def connect_tcp(self, host, port, **kwargs):
        self.dialled.append(host)
        if host in self._fail_on:
            raise httpcore.ConnectError("down")
        return object()

    async def sleep(self, seconds):  # pragma: no cover - interface
        pass


@pytest.mark.asyncio
async def test_dials_the_checked_address_not_the_host_name() -> None:
    inner, seen = FakeInner(), []
    backend = PinnedBackend(lambda host, ips: seen.append((host, list(ips))), inner=inner)
    with patch.object(pinned_http, "resolve_host", AsyncMock(return_value=_ips("203.0.113.7"))):
        await backend.connect_tcp("hook.example", 443)
    assert seen == [("hook.example", _ips("203.0.113.7"))]
    assert inner.dialled == ["203.0.113.7"]


@pytest.mark.asyncio
async def test_a_refused_address_is_never_dialled_and_resolution_happens_once() -> None:
    inner = FakeInner()
    resolve = AsyncMock(side_effect=[_ips("203.0.113.7"), _ips("127.0.0.1")])  # rebinding
    refuse = UnsafeURLError("loopback")

    def check(host, ips):
        if str(ips[0]) == "127.0.0.1":
            raise refuse

    backend = PinnedBackend(check, inner=inner)
    with patch.object(pinned_http, "resolve_host", resolve):
        await backend.connect_tcp("hook.example", 443)
    assert resolve.await_count == 1  # the second (rebound) answer is never asked for
    assert inner.dialled == ["203.0.113.7"]

    with patch.object(pinned_http, "resolve_host", AsyncMock(return_value=_ips("127.0.0.1"))):
        with pytest.raises(UnsafeURLError):
            await backend.connect_tcp("hook.example", 443)
    assert inner.dialled == ["203.0.113.7"]


@pytest.mark.asyncio
async def test_falls_back_to_the_next_checked_address_and_reports_the_last_error() -> None:
    inner = FakeInner(fail_on={"203.0.113.1"})
    backend = PinnedBackend(lambda host, ips: None, inner=inner)
    with patch.object(
        pinned_http, "resolve_host", AsyncMock(return_value=_ips("203.0.113.1", "203.0.113.2"))
    ):
        await backend.connect_tcp("h", 80)
    assert inner.dialled == ["203.0.113.1", "203.0.113.2"]

    inner = FakeInner(fail_on={"203.0.113.1"})
    with patch.object(pinned_http, "resolve_host", AsyncMock(return_value=_ips("203.0.113.1"))):
        with pytest.raises(httpcore.ConnectError):
            await PinnedBackend(lambda host, ips: None, inner=inner).connect_tcp("h", 80)


@pytest.mark.asyncio
async def test_unix_sockets_are_refused() -> None:
    with pytest.raises(httpcore.ConnectError):
        await PinnedBackend(lambda host, ips: None).connect_unix_socket("/var/run/x.sock")


@pytest.mark.asyncio
async def test_an_unresolvable_host_is_a_connect_error() -> None:
    with pytest.raises(httpcore.ConnectError):
        await pinned_http.resolve_host("no-such-host.invalid", 80)


async def _serve():
    async def handle(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


@pytest.mark.asyncio
async def test_end_to_end_request_goes_through_the_check_and_ignores_proxy_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    server, port = await _serve()
    seen: list[tuple[str, list]] = []
    client = build_pinned_client(verify=True, check=lambda h, ips: seen.append((h, list(ips))))
    try:
        response = await client.get(f"http://127.0.0.1:{port}/")
    finally:
        await client.aclose()
        server.close()
    assert response.text == "ok"
    assert seen and str(seen[0][1][0]) == "127.0.0.1"


@pytest.mark.asyncio
async def test_end_to_end_a_failing_check_stops_the_request() -> None:
    server, port = await _serve()

    def check(host, ips):
        raise UnsafeURLError("refused by policy")

    client = build_pinned_client(verify=True, check=check)
    try:
        with pytest.raises(UnsafeURLError):
            await client.get(f"http://127.0.0.1:{port}/")
    finally:
        await client.aclose()
        server.close()

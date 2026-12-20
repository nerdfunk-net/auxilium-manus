"""An ``httpx`` client that connects only to addresses it has checked itself.

``safe_urls`` checks what a host name resolves to, but the HTTP client then resolves the name
again to connect; a record with a short TTL can answer differently the second time (DNS
rebinding). Here the check and the connection use the *same* resolution: the network backend
resolves the host, passes every address to ``check`` and dials the checked IP. TLS still uses the
original host name for SNI and certificate verification, because httpcore starts TLS with the
origin host, not the dialled address.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Callable, Iterable, Sequence

import httpcore
import httpx

AddressCheck = Callable[[str, Sequence[ipaddress.IPv4Address | ipaddress.IPv6Address]], None]


async def resolve_host(host: str, port: int) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """Every distinct A / AAAA address of ``host`` (a literal IP resolves to itself)."""
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise httpcore.ConnectError(f"could not resolve {host}") from exc
    seen: dict[str, ipaddress.IPv4Address | ipaddress.IPv6Address] = {}
    for info in infos:
        address = ipaddress.ip_address(str(info[4][0]).split("%", 1)[0])
        seen.setdefault(str(address), address)
    return list(seen.values())


class PinnedBackend(httpcore.AsyncNetworkBackend):
    """Resolve, check, then dial the checked address."""

    def __init__(self, check: AddressCheck, inner: httpcore.AsyncNetworkBackend | None = None):
        self._check = check
        self._inner: httpcore.AsyncNetworkBackend = inner or httpcore.AnyIOBackend()  # type: ignore[assignment]

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[tuple] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        addresses = await resolve_host(host, port)
        self._check(host, addresses)  # raises UnsafeURLError: not wrapped, reaches the caller
        failure: Exception | None = None
        for address in addresses:
            try:
                return await self._inner.connect_tcp(
                    str(address),
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except httpcore.ConnectError as exc:
                failure = exc
        raise failure or httpcore.ConnectError(f"could not connect to {host}")

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise httpcore.ConnectError("unix sockets are not allowed")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def build_pinned_client(*, verify: bool, check: AddressCheck) -> httpx.AsyncClient:
    """A client that never follows redirects, ignores proxy environment variables and dials only
    addresses that passed ``check``."""
    transport = httpx.AsyncHTTPTransport(verify=verify, trust_env=False)
    transport._pool = httpcore.AsyncConnectionPool(  # noqa: SLF001 - httpx exposes no backend hook
        ssl_context=httpx.create_ssl_context(verify=verify, trust_env=False),
        network_backend=PinnedBackend(check),
    )
    return httpx.AsyncClient(transport=transport, follow_redirects=False, trust_env=False)

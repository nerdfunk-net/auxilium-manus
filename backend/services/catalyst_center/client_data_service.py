"""Wired clients from Cisco Catalyst Center: ``POST /dna/data/api/v1/clients/query`` (read-only).

The Clients Query API is an assurance view: it returns the clients the controller saw within a time
window, not a live MAC table. One request asks for the connected wired clients of one switch
(``connectedNetworkDeviceId`` = the network-device UUID, view ``Wired``) and is paged until a
short page comes back. Built from the published ``clients/query`` contract (lowercase operators,
scalar ``eq`` values, ``ipv4Address``, ``ipv6Addresses``, ``connection.vlanId``,
``connectedNetworkDevice.*``) and unit tests; the DevNet sandbox has no clients, so it is not
verified against a real controller (paging beyond 500 clients may also need the response
``cursor``).

``find_clients`` is the live lookup of Ask the Net (``find_catalyst_center_client``): one client by
MAC, IPv4 address or hostname, wired and wireless, over a short window. Same contract, same
caveats; the key filters (``macAddress``, ``ipv4Address``, ``hostname``) and the ``Wireless`` view
fields are not verified against a real controller either, so a key the controller rejects falls
back to a bounded scan, a hostname is always read that way (a short name has no equality filter),
and every answer is matched here again.
"""

from __future__ import annotations

import ipaddress
import time
from collections.abc import Awaitable, Callable
from typing import Any

from core.mac_address import colon_mac, mac_digits
from models.catalyst_center_facts import CatalystCenterClient, CatalystCenterClientLookup
from services.catalyst_center.client import CatalystCenterService
from services.catalyst_center.common.coerce import text
from services.catalyst_center.common.exceptions import (
    CatalystCenterAPIError,
    CatalystCenterValidationError,
)
from services.catalyst_center.common.ids import safe_device_id
from services.catalyst_center.credentials import CatalystCenterCredentials

CLIENTS_QUERY_PATH = "/dna/data/api/v1/clients/query"
VIEWS = ["Wired"]
LIVE_VIEWS = ["Wired", "Wireless"]
PAGE_LIMIT = 500
# A switch with more than 100 000 wired clients in the window is a configuration error, not data.
MAX_PAGES = 200
_MS_PER_HOUR = 3_600_000
MAX_LOOKBACK_HOURS = 168
# "Where is it now": the controller's assurance data lags the network by minutes, so the live
# lookup asks for the clients connected in the last half hour.
LIVE_WINDOW_MINUTES = 30
_MS_PER_MINUTE = 60_000
# A key the controller rejects is searched by reading this many pages (500 clients each).
SCAN_PAGES = 10
_KEY_FILTERS: dict[str, str] = {
    "mac_address": "macAddress",
    "ip_address": "ipv4Address",
    "hostname": "hostname",
}


class CatalystCenterClientDataService:
    def __init__(
        self,
        client: CatalystCenterService,
        credentials: CatalystCenterCredentials,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._client = client
        self._credentials = credentials
        self._clock = clock

    async def get_wired_clients(
        self, device_id: str, *, lookback_hours: int
    ) -> tuple[CatalystCenterClient, ...]:
        """Wired clients connected to the switch *device_id* (the controller's network-device
        UUID) that the controller saw during the last *lookback_hours*."""
        switch_id = safe_device_id(device_id)
        if not 1 <= lookback_hours <= MAX_LOOKBACK_HOURS:
            raise CatalystCenterValidationError(
                f"lookback_hours must be between 1 and {MAX_LOOKBACK_HOURS}"
            )
        end_ms = int(self._clock() * 1000)
        start_ms = end_ms - lookback_hours * _MS_PER_HOUR
        clients: list[CatalystCenterClient] = []
        for page in range(MAX_PAGES):
            rows = await self._query(
                start_ms,
                end_ms,
                views=VIEWS,
                # Operators are lowercase and ``eq`` takes one scalar value. Only clients that
                # are connected now answer "where is this host": a client that left the port
                # earlier in the window would be stored as its current location.
                filters=[
                    {"key": "connectedNetworkDeviceId", "operator": "eq", "value": switch_id},
                    {"key": "type", "operator": "eq", "value": "Wired"},
                    {"key": "connectionStatus", "operator": "eq", "value": "connected"},
                ],
                page=page,
            )
            clients.extend(_normalise(row) for row in rows)
            if len(rows) < PAGE_LIMIT:
                return tuple(clients)
        raise CatalystCenterAPIError(
            f"Catalyst Center reports more than {MAX_PAGES * PAGE_LIMIT} clients for the device"
        )

    async def find_clients(
        self,
        key: str,
        value: str,
        *,
        before_scan: Callable[[], Awaitable[None]] | None = None,
    ) -> CatalystCenterClientLookup:
        """The clients connected now (last ``LIVE_WINDOW_MINUTES``) whose *key* is *value*.

        *key* is ``mac_address`` (any notation), ``ip_address`` (IPv4) or ``hostname``. The
        controller filters on the key; if it answers 400 the window is read page by page
        (``SCAN_PAGES``) and matched here, after awaiting *before_scan* (the caller's chance to
        charge the budget or refuse). Rows are always matched here as well, so a filter the
        controller ignored cannot return other clients.
        """
        matcher = _matcher(key, value)
        end_ms = int(self._clock() * 1000)
        start_ms = end_ms - LIVE_WINDOW_MINUTES * _MS_PER_MINUTE
        base = [{"key": "connectionStatus", "operator": "eq", "value": "connected"}]
        if key == "hostname":
            # ``eq`` cannot say "pc1.*" (a short name matches the fully qualified one), and its
            # case rules are unknown: read the window and match here.
            return await self._scan(matcher, start_ms, end_ms, base, before_scan)
        keyed = [{"key": _KEY_FILTERS[key], "operator": "eq", "value": matcher.value}]
        try:
            clients, complete = await self._read(start_ms, end_ms, [*keyed, *base], matcher)
        except CatalystCenterValidationError:
            return await self._scan(matcher, start_ms, end_ms, base, before_scan)
        return CatalystCenterClientLookup(clients=clients, complete=complete)

    async def _scan(
        self,
        matcher: _Matcher,
        start_ms: int,
        end_ms: int,
        base: list[dict[str, str]],
        before_scan: Callable[[], Awaitable[None]] | None,
    ) -> CatalystCenterClientLookup:
        if before_scan is not None:
            await before_scan()
        clients, complete = await self._read(start_ms, end_ms, base, matcher)
        return CatalystCenterClientLookup(clients=clients, scanned=True, complete=complete)

    async def _read(
        self, start_ms: int, end_ms: int, filters: list[dict[str, str]], matcher: _Matcher
    ) -> tuple[tuple[CatalystCenterClient, ...], bool]:
        """The matching clients over up to ``SCAN_PAGES`` pages, and whether every page was read.

        ``False`` when the last page was still full: more clients may exist, so no match is not
        proof of absence. A controller that ignored a filter returns unrelated clients; the
        match here drops them.
        """
        found: list[CatalystCenterClient] = []
        for page in range(SCAN_PAGES):
            rows = await self._query(start_ms, end_ms, views=LIVE_VIEWS, filters=filters, page=page)
            found.extend(_matching(rows, matcher))
            if len(rows) < PAGE_LIMIT:
                return tuple(found), True
        return tuple(found), False

    async def _query(
        self,
        start_ms: int,
        end_ms: int,
        *,
        views: list[str],
        filters: list[dict[str, str]],
        page: int,
    ) -> list[dict[str, Any]]:
        """One page of ``clients/query``: the rows (dicts only), or an error if the body is odd."""
        payload = await self._client.request(
            self._credentials,
            "POST",
            CLIENTS_QUERY_PATH,
            json={
                "startTime": start_ms,
                "endTime": end_ms,
                "views": views,
                "filters": filters,
                # ``offset`` is 1-based in the Data API.
                "page": {"limit": PAGE_LIMIT, "offset": page * PAGE_LIMIT + 1},
            },
        )
        rows = payload.get("response") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise CatalystCenterAPIError(
                "Catalyst Center returned an unexpected clients response",
                code="invalid_response",
            )
        return [row for row in rows if isinstance(row, dict)]


class _Matcher:
    """What a client row must equal for one lookup key (the value is also the filter value)."""

    def __init__(self, key: str, value: str) -> None:
        self.key = key
        self.value = value

    def matches(self, client: CatalystCenterClient) -> bool:
        if self.key == "mac_address":
            return mac_digits(client.mac_address) == mac_digits(self.value)
        if self.key == "ip_address":
            return self.value in client.ip_addresses
        # As the stored lookup: a name with a dot is the whole name; a short one also matches the
        # first label of a fully qualified name (pc1 finds pc1.example.net, never pc10.example.net).
        name = (client.hostname or "").lower().rstrip(".")
        wanted = self.value.lower().rstrip(".")
        if "." in wanted:
            return name == wanted
        return name == wanted or name.startswith(f"{wanted}.")


def _matcher(key: str, value: str) -> _Matcher:
    """Validate *value* for *key* before any request, in the controller's spelling."""
    if key not in _KEY_FILTERS:
        raise CatalystCenterValidationError("Unknown client lookup key")
    if key == "mac_address":
        mac = colon_mac(value, upper=False)
        if mac is None:
            raise CatalystCenterValidationError("Not a MAC address")
        matcher = _Matcher(key, mac)
    elif key == "ip_address":
        try:
            matcher = _Matcher(key, str(ipaddress.IPv4Address(value.strip())))
        except ValueError:
            raise CatalystCenterValidationError("Not an IPv4 address") from None
    else:
        name = value.strip()
        if not name or len(name) > 255 or any(c.isspace() for c in name):
            raise CatalystCenterValidationError("Not a hostname")
        matcher = _Matcher(key, name)
    return matcher


def _matching(rows: list[dict[str, Any]], matcher: _Matcher) -> tuple[CatalystCenterClient, ...]:
    return tuple(c for c in (_normalise(row) for row in rows) if matcher.matches(c))


def _valid_address(candidate: str) -> str | None:
    """A global or private host address; link-local, loopback, multicast and the like are not unique
    to one host, so a lookup of them would report every client that used them."""
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError:
        return None
    if (
        address.is_unspecified
        or address.is_loopback
        or address.is_multicast
        or address.is_link_local
        or address.is_reserved
    ):
        return None
    return str(address)


def _addresses(*values: Any) -> tuple[str, ...]:
    found: list[str] = []
    for value in values:
        for item in value if isinstance(value, list) else [value]:
            candidate = text(item)
            address = _valid_address(candidate) if candidate is not None else None
            if address is not None and address not in found:
                found.append(address)
    return tuple(found)


def _section(row: dict[str, Any], key: str) -> dict[str, Any]:
    value = row.get(key)
    return value if isinstance(value, dict) else {}


def _normalise(row: dict[str, Any]) -> CatalystCenterClient:
    """Whitelist the fields of one client of the ``Wired`` or ``Wireless`` view (never the user it
    authenticated as)."""
    connection = _section(row, "connection")
    switch = _section(row, "connectedNetworkDevice")
    return CatalystCenterClient(
        mac_address=text(row.get("macAddress")) or text(row.get("id")),
        ip_addresses=_addresses(row.get("ipv4Address"), row.get("ipv6Addresses")),
        vlan=text(connection.get("vlanId")),
        port=text(switch.get("interfaceName")),
        connected_device_id=text(switch.get("connectedNetworkDeviceId")),
        connected_device_name=text(switch.get("connectedNetworkDeviceName")),
        client_type=text(row.get("type")),
        hostname=text(row.get("hostname")),
        ssid=text(connection.get("ssid")),
        site=text(_section(row, "location").get("siteHierarchy")),
    )

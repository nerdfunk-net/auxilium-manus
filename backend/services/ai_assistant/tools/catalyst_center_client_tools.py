"""Live client lookup in Catalyst Center for Ask the Net (doc/AI_TOOL_CHAIN.md §64).

``find_catalyst_center_client``: where a client (wired or wireless) is connected **now**, from the
controller's Clients API, as the calling user. The stored client data (``find_client``) is only as
new as its last collection; this reads the controller itself. A pure read, nothing is stored.

Data sharing, fail closed: the inventory **and** addresses switches, checked before any request
(the answer carries MAC and IP addresses, and the lookup key is one). Upstream error text never
reaches the model. The identifier is parsed by the same ``classify_identifier`` as ``find_client``.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Mapping
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from models.catalyst_center_facts import CatalystCenterClientLookup
from services.ai_assistant.catalyst_center_reader import CatalystReader, CatalystSource
from services.ai_assistant.data_sharing import DataClass, Rule, project_fields
from services.ai_assistant.tools.base import Tool, ToolContext, ToolOutput
from services.ai_assistant.tools.catalyst_center_tools import (
    CATALYST,
    CATALYST_READER_KEY,
    MAX_MATCHES,
)
from services.ai_assistant.tools.client_data_tools import classify_identifier
from services.ai_assistant.tools.controller_common import none_read, read_each, sources_or_error
from services.ai_assistant.tools.output import gate, json_output
from services.catalyst_center.client_data_service import LIVE_WINDOW_MINUTES
from services.catalyst_center.common.exceptions import CatalystCenterValidationError

# A lookup the controller cannot filter is searched by reading up to ten pages: that costs this
# much more of the user's Catalyst Center budget, charged only when it happens.
COST_CLIENT_SCAN = 4

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]

_IPV4_ONLY = ToolOutput(
    "Catalyst Center is searched by IPv4 address only; give an IPv4 address, a MAC address or a "
    "hostname.",
    is_error=True,
)
_NOT_AN_IDENTIFIER = ToolOutput("Give a MAC address, an IPv4 address or a hostname.", is_error=True)
_SCAN_REFUSED = (
    "Not searched further: this lookup needs a wider read of the controller and does not fit "
    "the user's Catalyst Center budget now. Try again in a minute."
)
_REJECTED = "Catalyst Center rejected the lookup (check the address or name)."
_NOT_CONNECTED = (
    "No client with this address or name is connected in Catalyst Center according to its last "
    f"{LIVE_WINDOW_MINUTES} minutes. It may be switched off, not yet reported by the controller "
    "(assurance data lags by minutes), or on a network this controller does not manage. This "
    "is not proof that it does not exist: compare with find_client (stored data), Nautobot and ACI."
)
_NOTE = (
    f"Live view of Catalyst Center (clients connected in the last {LIVE_WINDOW_MINUTES} "
    "minutes), not the stored client data. A wired client is on the switch port shown; a "
    "wireless client is on the access point and SSID shown, no port."
)
_SCAN_NOTE = (
    "The controller does not filter on this key, so its client list was read and searched here; "
    "when 'incomplete' is true the list was longer than what was read and a miss proves nothing."
)

# The address and the name of a client are the lookup key and the answer: both switches are
# required before any request, so every field is projected under the class it belongs to.
CLIENT_RULES: Mapping[str, Rule] = {
    **dict.fromkeys(("mac_address", "ip_addresses"), DataClass.ADDRESSES),
    **dict.fromkeys(
        (
            "client_type",
            "hostname",
            "vlan",
            "port",
            "ssid",
            "site",
            "connected_device_id",
            "connected_device_name",
        ),
        DataClass.INVENTORY,
    ),
}


class FindLiveClientInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: Text = Field(
        description="The client: a MAC address in any notation (aabb.cc00.0100, "
        "aa:bb:cc:00:01:00), an IPv4 address or a hostname."
    )


class _ScanRefused(Exception):
    """The late budget charge of a scan was refused."""


def _record(source: CatalystSource, client: Any, ctx: ToolContext) -> dict[str, Any]:
    shown, _ = project_fields(
        ctx.sharing, client.model_dump(exclude_none=True), CLIENT_RULES, skip_empty=True
    )
    return {"source_id": source.source_id, **shown}


async def _find_live_client(ctx: ToolContext, args: FindLiveClientInput) -> ToolOutput:
    if (blocked := gate(ctx, DataClass.INVENTORY, DataClass.ADDRESSES, indent=1)) is not None:
        return blocked
    candidates = classify_identifier(args.address)
    if not candidates:
        return _NOT_AN_IDENTIFIER
    if candidates[0][0] == "ip_address" and ipaddress.ip_address(candidates[0][1]).version != 4:
        return _IPV4_ONLY
    sources = await sources_or_error(ctx, CATALYST)
    if isinstance(sources, ToolOutput):
        return sources
    reader: CatalystReader = ctx.extras[CATALYST_READER_KEY]

    async def charge_scan() -> None:
        if not await reader.charge(COST_CLIENT_SCAN):
            raise _ScanRefused

    async def read(source: CatalystSource) -> tuple[CatalystSource, CatalystCenterClientLookup]:
        # A twelve-digit hex string can be a MAC or a hostname: the first reading that finds
        # a client decides, as in find_client.
        attempts: list[CatalystCenterClientLookup] = []
        for key, value in candidates:
            attempts.append(await source.clients.find_clients(key, value, before_scan=charge_scan))
            if attempts[-1].clients:
                break
        # The flags of every attempt count: a scan that stopped early is not undone by a later miss.
        lookup = CatalystCenterClientLookup(
            clients=attempts[-1].clients,
            scanned=any(a.scanned for a in attempts),
            complete=all(a.complete for a in attempts),
        )
        return source, lookup

    results, errors = await read_each(
        CATALYST,
        sources,
        read,
        known={_ScanRefused: _SCAN_REFUSED, CatalystCenterValidationError: _REJECTED},
    )
    if not results:
        return none_read(CATALYST, errors, verb="searched")
    return _answer(ctx, results, errors)


def _answer(
    ctx: ToolContext,
    results: list[tuple[CatalystSource, CatalystCenterClientLookup]],
    errors: list[dict[str, str]],
) -> ToolOutput:
    matches = [_record(source, c, ctx) for source, lookup in results for c in lookup.clients]
    matches.sort(key=lambda m: (m["source_id"], m.get("mac_address", "")))
    payload: dict[str, Any] = {
        "live": True,
        "window_minutes": LIVE_WINDOW_MINUTES,
        "matches": matches[:MAX_MATCHES],
        "note": _NOTE,
    }
    if len(matches) > MAX_MATCHES:
        payload["has_more"] = True
    if not matches:
        payload["message"] = _NOT_CONNECTED
    if any(lookup.scanned for _, lookup in results):
        payload["note"] = f"{_NOTE} {_SCAN_NOTE}"
        payload["incomplete"] = any(not lookup.complete for _, lookup in results)
    if errors:
        payload["source_errors"] = errors
    return json_output(ctx, payload)


def build_catalyst_center_client_tools() -> tuple[Tool, ...]:
    return (
        Tool(
            "find_catalyst_center_client",
            "Where is a client connected RIGHT NOW, from Cisco Catalyst Center (the live view of "
            "the controller, wired and wireless; also called DNAC). Give a MAC address, an IPv4 "
            "address or a hostname. Returns for each match the MAC, IP addresses, hostname, VLAN "
            "and the switch and port (wired) or the access point, SSID and site (wireless). Use "
            "it for 'where is this client now', 'is this PC on the network', 'has the laptop "
            "come online'; the stored client data (find_client) is only as new as its last "
            "collection. An empty matches list is an answer (not connected in the last "
            f"{LIVE_WINDOW_MINUTES} minutes, or not managed by this controller), not an error and "
            "not proof that the client does not exist. Needs the inventory and the addresses data "
            "switches.",
            FindLiveClientInput,
            _find_live_client,
        ),
    )

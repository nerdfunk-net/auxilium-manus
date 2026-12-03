"""SD-Access virtual networks for Ask the Net (doc/AI_TOOL_CHAIN.md §59).

One pure read, as the calling user: the layer 3 virtual networks of Cisco Catalyst Center (VRFs
such as ``INFRA_VN``) with the fabric sites they are deployed to, and their layer 2 VLANs.

Data sharing, fail closed: the inventory switch is checked before any request. Network names,
VLAN ids and fabric sites carry no addresses or free text. Upstream error text never reaches the
model.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from models.catalyst_center_facts import CatalystCenterVirtualNetworks
from services.ai_assistant.catalyst_center_reader import CatalystSource
from services.ai_assistant.data_sharing import (
    NEVER,
    DataClass,
    Rule,
    SharingPolicy,
    not_shared_marker,
    project_fields,
)
from services.ai_assistant.tools.base import Tool, ToolContext, ToolOutput
from services.ai_assistant.tools.catalyst_center_tools import CATALYST
from services.ai_assistant.tools.controller_common import none_read, read_each, sources_or_error
from services.ai_assistant.tools.output import json_output
from services.catalyst_center.common.exceptions import CatalystCenterNotFoundError

DEFAULT_LIMIT = 25
MAX_LIMIT = 50
MAX_VLANS_PER_NETWORK = 10
MAX_OTHER_VLANS = 20
_NOT_AVAILABLE = (
    "This Catalyst Center has no SD-Access API (an older release, or SD-Access is off)."
)

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class VirtualNetworksInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name_contains: Text | None = Field(
        None, description="Only virtual networks whose name contains this text (any case)."
    )
    fabric_site: Text | None = Field(
        None, description="Only networks deployed to this fabric site (exact hierarchy name)."
    )
    include_layer2: bool = Field(True, description="Also the layer 2 VLANs of each network.")
    limit: Annotated[int, Field(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT
    offset: Annotated[int, Field(ge=0, le=100_000)] = 0


# A layer 2 network is listed under its layer 3 network, so that name is not repeated.
LAYER2_RULES: Mapping[str, Rule] = {
    **dict.fromkeys(("vlan_name", "vlan_id", "traffic_type", "fabric_site"), DataClass.INVENTORY),
    "layer3_virtual_network": NEVER,
}


def _vlan(v: Any, policy: SharingPolicy) -> dict[str, Any]:
    # The tool is gated on the inventory switch before any read, and no field here needs more.
    row, _ = project_fields(policy, v.model_dump(), LAYER2_RULES, skip_empty=True)
    return row


def _network_row(
    n: Any,
    found: CatalystCenterVirtualNetworks,
    by_network: dict[str, list[Any]],
    args: VirtualNetworksInput,
    policy: SharingPolicy,
) -> dict[str, Any]:
    """One virtual network with, when asked, its layer 2 networks."""
    row: dict[str, Any] = {
        "name": n.name,
        "deployed": bool(n.fabric_sites),
        "fabric_sites": list(n.fabric_sites),
    }
    if args.include_layer2 and found.layer2_available:
        vlans = [
            v
            for v in by_network.get(n.name.lower(), [])
            if args.fabric_site is None or v.fabric_site == args.fabric_site
        ]
        row["layer2_count"] = len(vlans)
        row["layer2_networks"] = [_vlan(v, policy) for v in vlans[:MAX_VLANS_PER_NETWORK]]
    return row


def _orphan_vlans(found: CatalystCenterVirtualNetworks, args: VirtualNetworksInput) -> list[Any]:
    """Layer 2 networks whose layer 3 virtual network the controller does not list."""
    known = {n.name.lower() for n in found.networks}
    return [
        v
        for v in found.layer2
        if (v.layer3_virtual_network or "").lower() not in known
        and (args.fabric_site is None or v.fabric_site == args.fabric_site)
    ]


def _source_result(
    source_id: str,
    found: CatalystCenterVirtualNetworks,
    args: VirtualNetworksInput,
    policy: SharingPolicy,
) -> dict[str, Any]:
    needle = args.name_contains.lower() if args.name_contains else None
    networks = [
        n
        for n in found.networks
        if (needle is None or needle in n.name.lower())
        and (args.fabric_site is None or args.fabric_site in n.fabric_sites)
    ]
    networks.sort(key=lambda n: n.name.lower())
    by_network: dict[str, list[Any]] = {}
    for vlan in found.layer2:
        by_network.setdefault((vlan.layer3_virtual_network or "").lower(), []).append(vlan)
    rows = [
        _network_row(n, found, by_network, args, policy)
        for n in networks[args.offset : args.offset + args.limit]
    ]
    result: dict[str, Any] = {
        "source_id": source_id,
        "total": len(networks),
        "has_more": args.offset + args.limit < len(networks),
        "virtual_networks": rows,
    }
    if args.include_layer2 and not found.layer2_available:
        result["layer2_note"] = "This controller does not offer the layer 2 virtual network API."
    orphans = _orphan_vlans(found, args)
    if args.include_layer2 and args.name_contains is None and orphans:
        result["layer2_without_virtual_network_count"] = len(orphans)
        result["layer2_without_virtual_network"] = [
            _vlan(v, policy) for v in orphans[:MAX_OTHER_VLANS]
        ]
    return result


async def _list_virtual_networks(ctx: ToolContext, args: VirtualNetworksInput) -> ToolOutput:
    if not ctx.sharing.allows(DataClass.INVENTORY):
        return ToolOutput(json.dumps(not_shared_marker(DataClass.INVENTORY), indent=1))
    sources = await sources_or_error(ctx, CATALYST)
    if isinstance(sources, ToolOutput):
        return sources

    async def read(source: CatalystSource) -> dict[str, Any]:
        found = await source.fabric.list_virtual_networks()
        return _source_result(source.source_id, found, args, ctx.sharing)

    results, errors = await read_each(
        CATALYST, sources, read, known={CatalystCenterNotFoundError: _NOT_AVAILABLE}
    )
    if not results:
        return none_read(CATALYST, errors)
    payload: dict[str, Any] = {"sources": results}
    if errors:
        payload["source_errors"] = errors
    return json_output(ctx, payload)


def build_catalyst_center_vn_tools() -> tuple[Tool, ...]:
    return (
        Tool(
            "list_catalyst_center_virtual_networks",
            "List the SD-Access virtual networks of Cisco Catalyst Center: the layer 3 networks "
            "(VRFs such as INFRA_VN, DEFAULT_VN) with the fabric sites each is deployed to "
            "(deployed=false: defined but in no fabric site), and their layer 2 VLANs (name, "
            "VLAN id, traffic type, fabric site). Narrow with name_contains or fabric_site; "
            "page with limit/offset. Needs the inventory data switch.",
            VirtualNetworksInput,
            _list_virtual_networks,
        ),
    )

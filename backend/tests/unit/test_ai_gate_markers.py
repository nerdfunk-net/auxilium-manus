"""The not-shared marker of every tool that answers one with nothing shared (byte for byte).

The whole-call gates share ``tools/output.gate``. Two encodings are in use today: indented
(``indent=1``) and compact, by family. Which one a tool uses is model-facing, so this table pins it;
a change of an encoding is a decision, not a refactor (``doc/OPEN_AI_TODOS.md``).
"""

from __future__ import annotations

import asyncio
import json

import pytest

from services.ai_assistant.data_sharing import DataClass, SharingPolicy, not_shared_marker
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.tool_catalogue import every_tool
from services.ai_assistant.tools.base import ToolContext

NOTHING = SharingPolicy(inventory=False, addresses=False, content=False)

# tool name -> (the class its marker names, whether the marker is indented)
EXPECTED: dict[str, tuple[DataClass, bool]] = {
    "check_aci_connectivity": (DataClass.INVENTORY, True),
    "find_aci_contracts_between": (DataClass.INVENTORY, True),
    "find_aci_device": (DataClass.INVENTORY, True),
    "find_aci_endpoint": (DataClass.INVENTORY, True),
    "find_catalyst_center_client": (DataClass.INVENTORY, True),
    "find_catalyst_center_device": (DataClass.INVENTORY, True),
    "find_client": (DataClass.INVENTORY, False),
    "get_aci_contract": (DataClass.INVENTORY, True),
    "get_aci_device_details": (DataClass.INVENTORY, True),
    "get_aci_endpoint_history": (DataClass.INVENTORY, True),
    "get_aci_epg": (DataClass.INVENTORY, True),
    "get_bgp_session_status": (DataClass.ADDRESSES, False),
    "get_catalyst_center_device_details": (DataClass.INVENTORY, True),
    "get_catalyst_center_device_health": (DataClass.INVENTORY, True),
    "get_client_data_coverage": (DataClass.INVENTORY, False),
    "get_client_history": (DataClass.INVENTORY, False),
    "get_config_backup": (DataClass.CONTENT, False),
    "get_config_section": (DataClass.CONTENT, False),
    "get_device": (DataClass.INVENTORY, True),
    "get_device_attributes": (DataClass.INVENTORY, True),
    "get_device_facts": (DataClass.ADDRESSES, False),
    "get_device_name_matches": (DataClass.INVENTORY, True),
    "get_dns_lookup": (DataClass.INVENTORY, True),
    "get_glossary": (DataClass.INVENTORY, True),
    "get_interface_properties": (DataClass.ADDRESSES, False),
    "get_ip_owners": (DataClass.ADDRESSES, False),
    "get_neighbor_sources": (DataClass.INVENTORY, False),
    "get_next_free_ip": (DataClass.ADDRESSES, True),
    "get_routes": (DataClass.ADDRESSES, False),
    "get_snapshot_parse_issues": (DataClass.ADDRESSES, False),
    "get_virtual_chassis": (DataClass.INVENTORY, True),
    "list_aci_devices": (DataClass.INVENTORY, True),
    "list_aci_endpoints": (DataClass.INVENTORY, True),
    "list_aci_l3outs": (DataClass.INVENTORY, True),
    "list_aci_subnets": (DataClass.INVENTORY, True),
    "list_batfish_networks": (DataClass.INVENTORY, False),
    "list_batfish_snapshots": (DataClass.INVENTORY, False),
    "list_catalyst_center_border_handoffs": (DataClass.INVENTORY, True),
    "list_catalyst_center_devices": (DataClass.INVENTORY, True),
    "list_catalyst_center_fabric": (DataClass.INVENTORY, True),
    "list_catalyst_center_site_health": (DataClass.INVENTORY, True),
    "list_catalyst_center_sites": (DataClass.INVENTORY, True),
    "list_catalyst_center_transits": (DataClass.INVENTORY, True),
    "list_catalyst_center_virtual_networks": (DataClass.INVENTORY, True),
    "list_clients": (DataClass.INVENTORY, False),
    "list_config_backups": (DataClass.CONTENT, False),
    "list_devices": (DataClass.INVENTORY, True),
    "list_field_values": (DataClass.INVENTORY, True),
    "list_interfaces": (DataClass.ADDRESSES, True),
    "list_interfaces_by_mac": (DataClass.ADDRESSES, True),
    "list_ip_addresses": (DataClass.ADDRESSES, True),
    "list_prefixes": (DataClass.ADDRESSES, True),
    "list_snapshot_devices": (DataClass.INVENTORY, False),
    "list_virtual_chassis": (DataClass.INVENTORY, True),
    "offer_config_download": (DataClass.CONTENT, False),
    "render_topology": (DataClass.CONTENT, False),
    "render_walk_topology": (DataClass.INVENTORY, False),
    "search_aci_contracts": (DataClass.INVENTORY, True),
    "search_aci_epgs": (DataClass.INVENTORY, True),
    "search_config_backups": (DataClass.CONTENT, False),
    "search_devices": (DataClass.INVENTORY, True),
}


def _marker_of(tool) -> str | None:
    ctx = ToolContext(user_id=1, redactor=Redactor(), extras={}, sharing=NOTHING)
    try:
        out = asyncio.run(tool.handler(ctx, tool.input_model.model_construct()))
    except Exception:  # a handler that reads its reader first has no gate in front of it
        return None
    return out.content if "not_shared" in out.content and not out.is_error else None


def _first_marker_per_tool() -> dict[str, str]:
    found: dict[str, str] = {}
    for tool in every_tool():
        marker = _marker_of(tool)
        if marker is not None:
            found.setdefault(tool.name, marker)
    return found


FOUND = _first_marker_per_tool()


def test_the_tools_that_answer_a_marker_are_the_pinned_ones() -> None:
    assert set(FOUND) == set(EXPECTED)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_the_marker_is_byte_identical(name: str) -> None:
    data_class, indented = EXPECTED[name]
    expected = json.dumps(not_shared_marker(data_class), indent=1 if indented else None)
    assert FOUND[name] == expected

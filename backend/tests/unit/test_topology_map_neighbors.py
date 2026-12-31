"""Topology Map: reading one device's neighbours (doc/TOPOLOGY_MAP.md)."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from models.topology_map import LiveNeighborsRequest, NautobotNeighborsRequest
from services.ai_assistant.device_access import (
    DeviceCommandOutput,
    DeviceNotFoundError,
    ResolvedDevice,
)
from services.ai_assistant.device_families import DEFAULT_VRF, family_of
from services.neighbors import catalogue
from services.topology_map import neighbors

MODULE = "services.topology_map.neighbors"
_CDP = """-------------------------
Device ID: sw2.example.com
Entry address(es):
  IP address: 10.0.0.2
Platform: cisco C9300,  Capabilities: Switch IGMP
Interface: GigabitEthernet0/1,  Port ID (outgoing port): GigabitEthernet1/0/1
Holdtime : 150 sec

Version :
Cisco IOS Software

Total cdp entries displayed : 1
"""


def _device(name: str = "r1", platform: str | None = "cisco_ios") -> ResolvedDevice:
    return ResolvedDevice("src", "id-1", name, "10.0.0.1", platform, platform)


def _resolver(device: ResolvedDevice, *, known: tuple[str, ...] = ()) -> AsyncMock:
    resolver = AsyncMock()
    resolver.resolve.return_value = device

    async def without_address(name: str) -> ResolvedDevice:
        if name == device.name:
            return device
        if name in known:
            return _device(name)
        raise DeviceNotFoundError

    resolver.resolve_without_address.side_effect = without_address
    resolver.resolve_by_ip.return_value = None
    return resolver


def _runner(success: bool = True, error: str | None = None) -> AsyncMock:
    runner = AsyncMock()
    runner.run.return_value = DeviceCommandOutput(
        success,
        error,
        (("show cdp neighbors detail", _CDP), ("show lldp neighbors detail", "")),
    )
    return runner


def _live_request(**kwargs) -> LiveNeighborsRequest:
    return LiveNeighborsRequest(source_id="src", device_name="r1", credential_id=3, **kwargs)


async def _live(request, resolver, runner):
    with patch(f"{MODULE}.aload_custom_templates", AsyncMock(return_value=None)):
        return await neighbors.live_neighbors(request, user_id=7, resolver=resolver, runner=runner)


@pytest.mark.asyncio
async def test_cables_become_links() -> None:
    answer = {
        "items": [
            {"name": "Gi0/1", "connected_to": {"device": "r2", "interface": "Gi0/2"}},
            {"name": "Gi0/3"},
        ],
        "has_more": False,
        "returned": 2,
    }
    reader = AsyncMock()
    with patch(f"{MODULE}.dcim.list_interfaces", AsyncMock(return_value=answer)) as read:
        result = await neighbors.nautobot_neighbors(
            NautobotNeighborsRequest(source_id="src", device_name="r1"),
            resolver=_resolver(_device()),
            reader=reader,
        )

    assert read.call_args.kwargs["device"] == "id-1"
    assert [(x.local_port, x.neighbor, x.neighbor_port, x.via) for x in result.links] == [
        ("Gi0/1", "r2", "Gi0/2", "cable")
    ]
    assert (result.name, result.ip, result.links[0].in_inventory) == ("r1", "10.0.0.1", True)


@pytest.mark.asyncio
async def test_a_live_neighbour_takes_its_inventory_name() -> None:
    result = await _live(_live_request(), _resolver(_device(), known=("sw2",)), _runner())

    link = result.links[0]
    assert (link.neighbor, link.neighbor_ip, link.via) == ("sw2", "10.0.0.2", "cdp")
    assert link.in_inventory is True
    assert "Cisco IOS Software" not in result.model_dump_json()


@pytest.mark.asyncio
async def test_a_live_neighbour_outside_the_inventory_keeps_its_reported_name() -> None:
    result = await _live(_live_request(), _resolver(_device()), _runner())

    assert result.links[0].neighbor == "sw2.example.com"
    assert result.links[0].in_inventory is False


@pytest.mark.asyncio
async def test_a_failed_login_is_an_error_not_an_empty_list() -> None:
    with pytest.raises(neighbors.TopologyMapError, match="Authentication failed"):
        await _live(_live_request(), _resolver(_device()), _runner(False, "Authentication failed"))


@pytest.mark.asyncio
async def test_an_unknown_platform_asks_for_the_device_type() -> None:
    resolver = _resolver(_device(platform=None))
    runner = _runner()

    with pytest.raises(neighbors.TopologyMapError, match="device type"):
        await _live(_live_request(), resolver, runner)
    runner.run.assert_not_called()

    await _live(_live_request(network_driver="cisco_ios"), resolver, runner)
    assert runner.run.call_args.kwargs["network_driver"] == "cisco_ios"


@pytest.mark.asyncio
async def test_the_inventory_driver_wins_over_the_users_choice() -> None:
    runner = _runner()

    await _live(_live_request(network_driver="arista_eos"), _resolver(_device()), runner)

    assert runner.run.call_args.kwargs["network_driver"] == "cisco_ios"


@pytest.mark.parametrize(
    ("verdict", "matched", "note"),
    [
        ({"matched": True, "device": "sw2", "note": "by address"}, True, None),
        ({"matched": False}, False, None),
        ({"matched": None, "note": "not looked up (limit)"}, False, "not looked up (limit)"),
        ({"matched": None, "note": "lookup failed"}, False, "lookup failed"),
    ],
)
def test_a_live_link_says_why_its_neighbour_is_unclear(verdict, matched, note) -> None:
    link = neighbors._live_link(
        {"neighbor_name": "sw2.example.com", "protocol": "cdp", "inventory": verdict}
    )

    assert (link.in_inventory, link.inventory_note) == (matched, note)


@pytest.mark.parametrize(
    "driver",
    ["arista_eos", "cisco_ios", "cisco_nxos", "cisco_xe", "cisco_xr", "juniper_junos"],
)
def test_every_device_type_the_map_offers_can_be_read(driver: str) -> None:
    plan = catalogue.plan_discovery(family_of(driver) or "", "l2", "", DEFAULT_VRF)

    assert plan.commands

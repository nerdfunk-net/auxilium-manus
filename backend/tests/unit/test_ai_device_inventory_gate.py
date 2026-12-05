"""A device reference is an inventory fact: proposals and neighbour reads need the inventory switch,
and an IPv4 address needs the addresses switch too (D1-c).

Before, the content switch alone let the model learn which inventory device an address belongs to
(by proposing a command against it) and which neighbours are inventory devices.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from _ai_helpers import FakeDeviceResolver, tool_context

from core.config import settings
from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.device_access import ResolvedDevice
from services.ai_assistant.tools import device_tools, learn_tools, neighbor_tools, probe_tools
from services.ai_assistant.tools.device_tools import DEVICE_RESOLVER_KEY

IOS = ResolvedDevice("nb1", "dev-1", "LAB", "10.1.2.3", "cisco_ios", "cisco_ios")
CONTENT = SharingPolicy(content=True)
CONTENT_INVENTORY = SharingPolicy(content=True, inventory=True)
ALL = SharingPolicy(content=True, inventory=True, addresses=True)

# tool name -> (the tool, its other required input)
PROPOSALS = {
    "propose_device_command": (device_tools.build_device_tools, {"commands": ["show version"]}),
    "propose_ping_traceroute": (probe_tools.build_probe_tools, {"target": "192.168.178.241"}),
    "propose_neighbor_discovery": (
        lambda: neighbor_tools.build_neighbor_live_tools(with_results=False),
        {"layer": "l2"},
    ),
    "propose_feature_learn": (learn_tools.build_learn_tools, {"feature": "ospf"}),
    "propose_bgp_neighbor_detail": (learn_tools.build_learn_tools, {"neighbor": "10.0.0.2"}),
}


@pytest.fixture(autouse=True)
def _secret(monkeypatch) -> None:
    monkeypatch.setattr(settings, "secret_key", "k" * 40)


def _call(name: str, sharing: SharingPolicy, device: str, resolver: FakeDeviceResolver):
    build, extra = PROPOSALS[name]
    tool = next(t for t in build() if t.name == name)
    ctx = tool_context({DEVICE_RESOLVER_KEY: resolver}, sharing=sharing, user_id=7)
    args = tool.input_model(device=device, **extra)
    return asyncio.run(tool.handler(ctx, args))


@pytest.mark.parametrize("name", sorted(PROPOSALS))
def test_a_named_device_needs_the_inventory_switch(name: str) -> None:
    resolver = FakeDeviceResolver(IOS)

    refused = _call(name, CONTENT, "LAB", resolver)

    assert json.loads(refused.content)["not_shared"] == "inventory_data"
    assert refused.proposal is None
    assert resolver.calls == []  # nothing was looked up
    assert _call(name, CONTENT_INVENTORY, "LAB", resolver).proposal is not None


@pytest.mark.parametrize("name", sorted(PROPOSALS))
def test_an_ipv4_reference_also_needs_the_addresses_switch(name: str) -> None:
    resolver = FakeDeviceResolver(IOS)

    refused = _call(name, CONTENT_INVENTORY, "10.1.2.3", resolver)

    assert json.loads(refused.content)["not_shared"] == "device_addresses"
    assert refused.proposal is None
    assert resolver.ips == []  # the address was never looked up
    assert _call(name, ALL, "10.1.2.3", resolver).proposal is not None


def test_the_neighbour_sources_look_up_an_ipv4_device_only_with_the_addresses_switch() -> None:
    resolver = FakeDeviceResolver(IOS)
    tool = next(t for t in neighbor_tools.build_neighbor_source_tools())
    ctx = tool_context({DEVICE_RESOLVER_KEY: resolver}, sharing=CONTENT_INVENTORY, user_id=7)

    out = asyncio.run(tool.handler(ctx, tool.input_model(device="10.1.2.3")))

    assert json.loads(out.content)["not_shared"] == "device_addresses"
    assert resolver.ips == []

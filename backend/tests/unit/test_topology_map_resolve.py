"""Applying the device function rules to the devices of a map (doc/TOPOLOGY_MAP.md)."""

from __future__ import annotations

from typing import Any

import pytest

from models.topology_map_functions import DeviceFunctionSettings, ResolveDevice
from services.topology_map import function_resolver as resolver

RULES = DeviceFunctionSettings(
    rules=[
        {"source": "tag", "value": "Core", "function": "Core"},
        {
            "source": "custom_field",
            "field": "net_role",
            "value": "dist",
            "function": "Distribution",
        },
        {"source": "role", "value": "access switch", "function": "Access"},
        {"source": "name", "value": "^fw-", "function": "Firewall"},
    ]
)


def _facts(name: str, **fields: Any) -> dict[str, Any]:
    return {"name": name, "role": None, "tags": [], "_custom_field_data": {}, **fields}


def _devices(*names: str, known: bool = True) -> list[ResolveDevice]:
    return [ResolveDevice(name=n, inventory_name=n if known else None) for n in names]


async def _resolve(devices: list[ResolveDevice], rows: list[dict[str, Any]]) -> dict[str, Any]:
    asked: list[list[str]] = []

    async def load(names: list[str]) -> list[dict[str, Any]]:
        asked.append(names)
        return rows

    found = await resolver.resolve_functions(RULES, devices, load)
    return {name: (f.function, f.rule) for name, f in found.functions.items()}


@pytest.mark.asyncio
async def test_each_source_can_decide() -> None:
    rows = [
        _facts("a", tags=[{"name": "core"}]),
        _facts("b", _custom_field_data={"net_role": ["x", "DIST"]}),
        _facts("c", role={"name": "Access Switch"}),
        _facts("FW-1"),
        _facts("e"),
    ]

    assert await _resolve(_devices("a", "b", "c", "FW-1", "e"), rows) == {
        "a": ("Core", 1),
        "b": ("Distribution", 2),
        "c": ("Access", 3),
        "FW-1": ("Firewall", 4),
        "e": ("Unknown", None),
    }


@pytest.mark.asyncio
async def test_the_first_matching_rule_wins() -> None:
    rows = [_facts("fw-1", tags=[{"name": "core"}])]

    assert await _resolve(_devices("fw-1"), rows) == {"fw-1": ("Core", 1)}


@pytest.mark.asyncio
async def test_a_device_outside_the_inventory_only_has_its_name() -> None:
    rows = [_facts("fw-9", tags=[{"name": "core"}])]

    assert await _resolve(_devices("fw-9", known=False), rows) == {"fw-9": ("Firewall", 4)}


@pytest.mark.asyncio
async def test_nautobot_is_not_asked_when_only_names_decide() -> None:
    async def load(names: list[str]) -> list[dict[str, Any]]:
        raise AssertionError("not needed")

    rules = DeviceFunctionSettings(rules=[{"source": "name", "value": "sw", "function": "Access"}])

    found = await resolver.resolve_functions(rules, _devices("SW1"), load)

    assert found.functions["SW1"].function == "Access"


@pytest.mark.asyncio
async def test_a_name_that_two_devices_have_is_not_guessed() -> None:
    rows = [_facts("fw-1", tags=[{"name": "core"}]), _facts("fw-1", tags=[])]
    loaded = []

    async def load(names: list[str]) -> list[dict[str, Any]]:
        loaded.append(names)
        return rows

    found = await resolver.resolve_functions(RULES, _devices("fw-1"), load)

    # Neither row's tag decides; the name still does.
    assert found.functions["fw-1"].function == "Firewall"
    assert "more than one device" in (found.functions["fw-1"].note or "")


@pytest.mark.asyncio
async def test_a_slow_name_rule_is_left_out_and_reported() -> None:
    async def load(names: list[str]) -> list[dict[str, Any]]:
        return []

    rules = DeviceFunctionSettings(
        rules=[
            {"source": "name", "value": "(a+)+$", "function": "Core"},
            {"source": "name", "value": "^a", "function": "Access"},
        ]
    )
    slow = [f"{'a' * 40}!{i}" for i in range(20)]

    found = await resolver.resolve_functions(rules, _devices(*slow), load)

    assert {f.function for f in found.functions.values()} == {"Access"}
    assert found.warnings == ["Rule 1 was left out: its expression takes too long."]

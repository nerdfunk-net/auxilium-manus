"""``render_port_panel`` and the port panel layout (doc/AI_TOOL_CHAIN.md §67)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from _ai_helpers import InMemoryResultBackend, allow_all_permissions
from ntc_templates.parse import parse_output

from services.ai_assistant.data_sharing import DataClass, SharingPolicy
from services.ai_assistant.device_access import DeviceNotFoundError, ResolvedDevice
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.results.access import PERMISSION_CHECK_KEY, RESULT_STORE_KEY
from services.ai_assistant.results.store import ResultStore, StoredResult
from services.ai_assistant.switch_panel import panel
from services.ai_assistant.tools.base import ToolContext, ToolOutput
from services.ai_assistant.tools.device_tools import DEVICE_RESOLVER_KEY
from services.ai_assistant.tools.port_panel_tools import build_port_panel_tools

USER = 4


def row(name: str, link: str = "up", protocol: str = "up (connected)") -> dict[str, Any]:
    return {"interface": name, "link_status": link, "protocol_status": protocol}


@pytest.mark.parametrize(
    ("link", "protocol", "expected"),
    [
        ("up", "up (connected)", "up"),
        ("up", "up", "up"),
        ("up", "", "up"),
        ("administratively down", "down (disabled)", "disabled"),
        ("down (Administratively down)", "", "disabled"),
        ("down", "down (notconnect)", "down"),
        ("down", "down (err-disabled)", "down"),
        ("up", "down", "down"),
    ],
)
def test_port_state(link: str, protocol: str, expected: str) -> None:
    assert panel.port_state(link, protocol) == expected


_SAMPLES = {
    "cisco_xr": (
        "GigabitEthernet0/0/0/0 is up, line protocol is up\n"
        "GigabitEthernet0/0/0/1 is up, line protocol is down\n"
        "TenGigE0/0/0/2 is administratively down, line protocol is administratively down\n"
        "MgmtEth0/RP0/CPU0/0 is up, line protocol is up\n"
    ),
    "arista_eos": (
        "Ethernet1 is up, line protocol is up (connected)\n"
        "Ethernet2 is disabled, line protocol is down (disabled)\n"
    ),
    "juniper_junos": (
        "Physical interface: ge-0/0/0, Enabled, Physical link is Up\n"
        "Physical interface: xe-0/0/1, Enabled, Physical link is Down\n"
        "Physical interface: fxp0, Enabled, Physical link is Up\n"
    ),
}


@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        (
            "cisco_xr",
            {
                "GigabitEthernet0/0/0/0": "up",
                "GigabitEthernet0/0/0/1": "down",
                "TenGigabitEthernet0/0/0/2": "disabled",
                "MgmtEth0/RP0/CPU0/0": "up",
            },
        ),
        ("arista_eos", {"Ethernet1": "up", "Ethernet2": "disabled"}),
        ("juniper_junos", {"ge-0/0/0": "up", "xe-0/0/1": "down", "fxp0": "up"}),
    ],
)
def test_states_from_the_platform_templates(platform: str, expected: dict[str, str]) -> None:
    rows = parse_output(platform=platform, command="show interfaces", data=_SAMPLES[platform])

    ports = panel.ports_from_rows(rows)

    assert {p["name"]: p["state"] for p in ports} == expected


def test_the_detail_names_the_line_protocol_of_ios_xr() -> None:
    rows = parse_output(platform="cisco_xr", command="show interfaces", data=_SAMPLES["cisco_xr"])

    assert panel.ports_from_rows(rows)[1]["detail"] == "up, line protocol is down"


def test_ports_are_physical_and_canonically_named() -> None:
    ports = panel.ports_from_rows(
        [
            row("Gi1/0/1"),
            row("Ethernet0/1"),
            row("Vlan10"),
            row("Loopback0"),
            row("Port-channel1"),
            row("GigabitEthernet0/0.100"),
            {"_command": "show interfaces", "_error": "no match"},
        ]
    )

    assert [p["name"] for p in ports] == ["GigabitEthernet1/0/1", "Ethernet0/1"]


def _positions(layout: panel.Layout) -> dict[str, tuple[int, int]]:
    found = {}
    for b in layout.blocks:
        for i, name in enumerate(b.port_names()):
            step = b.size + b.gap
            found[name] = (b.x + (i // b.rows) * step, b.y + (i % b.rows) * step)
    return found


def test_model_layout_places_odd_ports_on_top_and_appends_unknown_ports() -> None:
    names = ["GigabitEthernet1/0/1", "GigabitEthernet1/0/2", "GigabitEthernet0/0"]
    layout, origin = panel.build_layout("c9300-24t", names)
    at = _positions(layout)

    assert origin == "model"
    assert at["GigabitEthernet1/0/1"] == (16, 16)
    assert at["GigabitEthernet1/0/2"] == (16, 44)
    assert at["GigabitEthernet0/0"][1] > at["GigabitEthernet1/0/2"][1]


@pytest.mark.parametrize(
    ("ports", "sockets"),
    [(1, 8), (8, 8), (9, 16), (17, 32), (33, 64), (52, 64), (65, 72), (130, 136)],
)
def test_unknown_model_gets_the_smallest_generic_switch(ports: int, sockets: int) -> None:
    names = [f"GigabitEthernet1/0/{i}" for i in range(1, ports + 1)]

    layout, origin = panel.build_layout("IOSv", names)

    assert origin == "generic"
    assert layout.capacity() == sockets
    at = _positions(layout)
    assert set(at) == set(names)
    assert len(set(at.values())) == ports


def test_generic_sockets_are_filled_in_numeric_order() -> None:
    names = ["Ethernet0/10", "Ethernet0/2", "Ethernet0/1"]

    layout, _ = panel.build_layout(None, names)

    assert layout.blocks[0].names == ["Ethernet0/1", "Ethernet0/2", "Ethernet0/10"]


class _Resolver:
    def __init__(self, device: ResolvedDevice | None) -> None:
        self._device = device

    async def resolve(self, name: str) -> ResolvedDevice:
        if self._device is None:
            raise DeviceNotFoundError
        return self._device


def _run(
    rows: list[dict[str, Any]], *, content: bool = True, device_id: str = "d1"
) -> tuple[ToolOutput, ResultStore]:
    store = ResultStore(InMemoryResultBackend())
    classes = frozenset({DataClass.CONTENT})
    meta = {"device_name": "LAB", "device_id": "d1", "source_id": "s"}

    async def go() -> ToolOutput:
        raw = await store.put(
            USER, StoredResult(kind="device_output", data_classes=classes, text="x", meta=meta)
        )
        handle = await store.put(
            USER,
            StoredResult(
                kind="parsed_output",
                data_classes=classes,
                rows=rows,
                meta={"source_handle": raw},
            ),
        )
        device = ResolvedDevice("s", device_id, "LAB", "10.0.0.1", None, None, "C9300-24T")
        ctx = ToolContext(
            user_id=USER,
            redactor=Redactor(),
            extras={
                RESULT_STORE_KEY: store,
                DEVICE_RESOLVER_KEY: _Resolver(device),
                PERMISSION_CHECK_KEY: allow_all_permissions,
            },
            sharing=SharingPolicy(content=content),
        )
        (tool,) = build_port_panel_tools()
        return await tool.handler(ctx, tool.input_model(handle=handle))

    return asyncio.run(go()), store


def test_tool_answers_counts_and_stores_the_panel_out_of_the_models_reach() -> None:
    out, store = _run(
        [row("GigabitEthernet1/0/1"), row("GigabitEthernet1/0/2", "down", "down (notconnect)")]
    )

    answer = json.loads(out.content)
    assert answer["counts"] == {"up": 1, "down": 1, "disabled": 0}
    assert answer["down"] == ["GigabitEthernet1/0/2"]
    assert out.proposal is not None and out.proposal["device"] == "LAB"
    stored = asyncio.run(store.get(USER, out.proposal["handle"]))
    assert stored is not None and stored.meta is not None
    assert stored.meta["model_hidden"] is True
    assert stored.meta["layout_origin"] == "model"


def test_layout_is_not_taken_from_a_different_device_of_the_same_name() -> None:
    out, store = _run([row("GigabitEthernet1/0/1")], device_id="other")

    assert out.proposal is not None
    stored = asyncio.run(store.get(USER, out.proposal["handle"]))
    assert stored is not None and stored.meta is not None
    assert stored.meta["layout_origin"] == "generic"


def test_a_cut_name_list_says_so() -> None:
    out, _ = _run([row(f"Ethernet1/{i}", "down", "down") for i in range(1, 42)])

    answer = json.loads(out.content)
    assert len(answer["down"]) == 40
    assert answer["names_truncated"] is True


def test_more_ports_than_the_panel_holds_is_reported_as_partial() -> None:
    out, store = _run([row(f"Ethernet1/{i}") for i in range(1, panel.MAX_PORTS + 2)])

    assert json.loads(out.content)["partial"] is True
    assert out.proposal is not None
    stored = asyncio.run(store.get(USER, out.proposal["handle"]))
    assert stored is not None and stored.partial and stored.rows is not None
    assert len(stored.rows) == panel.MAX_PORTS


def test_content_switch_off_draws_nothing() -> None:
    out, _ = _run([row("GigabitEthernet1/0/1")], content=False)

    assert out.proposal is None
    assert "not_shared" in out.content


def test_rows_without_physical_ports_are_refused() -> None:
    out, _ = _run([row("Vlan1")])

    assert out.is_error and out.proposal is None

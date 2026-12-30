"""``render_topology`` and ``render_walk_topology`` (doc/AI_TOOL_CHAIN.md §69)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from _ai_helpers import InMemoryResultBackend, allow_all_permissions

from services.ai_assistant import prompts
from services.ai_assistant.data_sharing import DataClass, SharingPolicy
from services.ai_assistant.device_exec_service import _shape_blocks
from services.ai_assistant.providers.base import ToolCall
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.results.access import PERMISSION_CHECK_KEY, RESULT_STORE_KEY
from services.ai_assistant.results.store import ResultStore, StoredResult
from services.ai_assistant.run_reader import RunAccessError
from services.ai_assistant.tools.base import Toolbox, ToolContext, ToolOutput
from services.ai_assistant.tools.run_tools import run_viewer_extras
from services.ai_assistant.tools.topology_tools import (
    build_topology_tools,
    build_walk_topology_tools,
)

USER = 7
SHARE = SharingPolicy(inventory=True, addresses=True, content=True)

CDP = """-------------------------
Device ID: sw2.example.com
Entry address(es):
  IP address: 192.0.2.2
Platform: cisco WS-C3850-24P,  Capabilities: Switch IGMP
Interface: GigabitEthernet1/0/1,  Port ID (outgoing port): GigabitEthernet0/24
Holdtime : 150 sec

Version :
Cisco IOS Software, IOS-XE Software

advertisement version: 2
Management address(es):
  IP address: 192.0.2.2
"""

LLDP_WITHOUT_NAME = """------------------------------------------------
Local Intf: Gi1/0/1
Chassis id: aabb.ccdd.eeff
Port id: Gi0/24
Port Description: GigabitEthernet0/24
System Name: 

System Description:
Cisco IOS Software

Time remaining: 100 seconds
System Capabilities: B
Enabled Capabilities: B
Management Addresses:
    IP: 192.0.2.2
"""

RECORD: dict[str, Any] = {
    "visited": [
        {"name": "core1", "ip": "10.1.0.1", "depth": 0},
        {"name": "sw2", "ip": "10.1.0.2", "depth": 1},
    ],
    "seen_not_visited": [
        {"name": "ap-1", "ip": None, "reason": "not_infrastructure", "depth": 2},
        {"name": "far", "ip": "172.16.0.9", "reason": "out_of_scope", "depth": 1},
    ],
    "edges": [
        {"from": "core1", "local_port": "Gi1", "to": "sw2", "remote_port": "Gi2",
         "to_ip": "10.1.0.2"},
        {"from": "sw2", "local_port": "Gi2", "to": "core1", "remote_port": "Gi1",
         "to_ip": "10.1.0.1"},
        {"from": "sw2", "local_port": "Gi3", "to": "ap-1", "remote_port": "Gi0", "to_ip": None},
        {"from": "core1", "local_port": "Gi4", "to": "far", "remote_port": "Gi0",
         "to_ip": "172.16.0.9"},
    ],
    "truncated": False,
}  # fmt: skip


@pytest.fixture
def store() -> ResultStore:
    return ResultStore(InMemoryResultBackend())


def _cdp_run(
    store: ResultStore,
    device: str = "LAB",
    *,
    output: str = CDP,
    command: str = "show cdp neighbors detail",
    **meta: Any,
) -> str:
    text, _, spans = _shape_blocks([(command, output)], Redactor().redact)
    return asyncio.run(
        store.put(
            USER,
            StoredResult(
                kind="device_command",
                data_classes=frozenset({DataClass.CONTENT}),
                text=text,
                meta={
                    "commands": [command],
                    "spans": spans,
                    "network_driver": "cisco_ios",
                    "platform": "cisco_ios",
                    "device_name": device,
                    **meta,
                },
            ),
        )
    )


class _Reader:
    def __init__(self, record: Any = RECORD, *, denied: bool = False) -> None:
        self.record, self.denied = record, denied

    async def get_run(self, run_id):  # noqa: ANN001, ANN201
        if self.denied:
            raise RunAccessError("no")
        envelope = {"devices": {}, "metadata": {"disc-1.discovery": self.record}}
        step = {"step_node_id": "disc-1", "output": {"outcomes": {"success": envelope}}}
        return {"id": run_id, "step_results": [step], "device_groups": []}


def _call(
    store: ResultStore,
    name: str,
    args: dict[str, Any],
    *,
    sharing: SharingPolicy = SHARE,
    reader: Any = None,
) -> ToolOutput:
    extras = {
        RESULT_STORE_KEY: store,
        PERMISSION_CHECK_KEY: allow_all_permissions,
        **run_viewer_extras(reader or _Reader(), sharing),
    }
    ctx = ToolContext(user_id=USER, redactor=Redactor(), extras=extras, sharing=sharing)
    box = Toolbox([*build_topology_tools(), *build_walk_topology_tools()], ctx)
    return asyncio.run(box.execute(ToolCall("1", name, args)))


def _stored(store: ResultStore, out: ToolOutput) -> StoredResult:
    assert out.proposal is not None, out.content
    stored = asyncio.run(store.get(USER, out.proposal["handle"]))
    assert stored is not None and stored.meta is not None
    return stored


def test_a_cdp_run_is_drawn_and_kept_from_the_model(store) -> None:
    out = _call(store, "render_topology", {"handles": [_cdp_run(store)]})

    stored = _stored(store, out)
    assert stored.meta["model_hidden"] is True
    assert stored.permissions == frozenset({"netmiko:execute"})
    assert 'n1["LAB"]' in stored.text and "sw2.example.com" in stored.text
    assert "Gi1/0/1 - Gi0/24" in stored.text
    assert "192.0.2.2" not in stored.text
    assert json.loads(out.content)["links"] == 1
    assert "sw2" not in out.content.replace("LAB", "")
    assert out.proposal["counts"] == {"devices": 2, "links": 1}


@pytest.mark.parametrize(
    "sharing",
    [
        SharingPolicy(inventory=True, content=False),
        SharingPolicy(inventory=False, content=True),
    ],
)
def test_a_cdp_diagram_needs_content_and_inventory(store, sharing) -> None:
    out = _call(store, "render_topology", {"handles": [_cdp_run(store)]}, sharing=sharing)

    assert out.proposal is None
    assert "not_shared" in out.content


def test_an_unknown_handle_is_refused(store) -> None:
    out = _call(store, "render_topology", {"handles": ["res_000000000000"]})

    assert out.is_error and out.proposal is None


def test_a_walk_is_drawn_with_its_unvisited_neighbours(store) -> None:
    out = _call(store, "render_walk_topology", {"run_id": 7})

    stored = _stored(store, out)
    assert stored.permissions == frozenset({"workflow_runs:read"})
    assert out.proposal["counts"] == {"devices": 4, "links": 3}
    assert 'n1["core1"]' in stored.text
    assert '["ap-1 (not infrastructure)"]:::unread' in stored.text
    assert "10.1.0" not in stored.text and "172.16" not in stored.text


@pytest.mark.parametrize(
    ("args", "devices"),
    [({"infrastructure_only": True}, 3), ({"max_depth": 0}, 1), ({"max_depth": 1}, 3)],
)
def test_a_walk_can_be_filtered(store, args, devices) -> None:
    out = _call(store, "render_walk_topology", {"run_id": 7, **args})

    assert out.proposal["counts"]["devices"] == devices


@pytest.mark.parametrize("missing", ["inventory", "addresses", "content"])
def test_a_walk_needs_all_three_switches(store, missing) -> None:
    flags = {"inventory": True, "addresses": True, "content": True, missing: False}

    out = _call(store, "render_walk_topology", {"run_id": 7}, sharing=SharingPolicy(**flags))

    assert out.proposal is None and "not_shared" in out.content


def test_a_run_the_user_cannot_see_is_refused(store) -> None:
    out = _call(store, "render_walk_topology", {"run_id": 7}, reader=_Reader(denied=True))

    assert out.is_error and "cannot access" in out.content


def test_a_run_without_a_walk_says_so(store) -> None:
    out = _call(store, "render_walk_topology", {"run_id": 7}, reader=_Reader(record="x"))

    assert out.is_error and "no Discover Network record" in out.content


def test_a_run_of_propose_device_command_is_drawn_from_its_parsed_handle(store) -> None:
    # The case from the first live try: both commands typed by the model, LLDP switched off, and
    # the handle of the parsed rows (not of the raw output) passed on.
    commands = ["show cdp neighbors detail", "show lldp neighbors detail"]
    text, _, spans = _shape_blocks(
        list(zip(commands, [CDP, "% LLDP is not enabled\n"], strict=True)), Redactor().redact
    )
    raw = asyncio.run(
        store.put(
            USER,
            StoredResult(
                kind="device_command",
                data_classes=frozenset({DataClass.CONTENT}),
                text=text,
                meta={
                    "commands": commands,
                    "spans": spans,
                    "network_driver": "cisco_ios",
                    "platform": "cisco_ios",
                    "device_name": "LAB",
                },
            ),
        )
    )
    parsed = asyncio.run(
        store.put(
            USER,
            StoredResult(
                kind="parsed_output",
                data_classes=frozenset({DataClass.CONTENT}),
                rows=[],
                meta={"source_handle": raw},
            ),
        )
    )

    out = _call(store, "render_topology", {"handles": [parsed]})

    assert out.proposal is not None, out.content
    assert out.proposal["counts"] == {"devices": 2, "links": 1}


def test_the_model_is_told_that_any_confirmed_run_can_be_drawn() -> None:
    (tool,) = build_topology_tools()
    text = tool.description + tool.spec.input_schema["properties"]["handles"]["description"]

    assert "propose_device_command" in text
    assert "show cdp neighbors detail" in text
    assert "propose_device_command" in prompts.NEIGHBOR_PROMPT


def _cdp(name: str, address: str, local: str, remote: str) -> str:
    return (
        CDP.replace("sw2.example.com", name)
        .replace("192.0.2.2", address)
        .replace("GigabitEthernet1/0/1", local)
        .replace("GigabitEthernet0/24", remote)
    )


def test_two_runs_join_when_inventory_and_cdp_names_differ(store) -> None:
    core = _cdp_run(
        store,
        "lab-core-01",
        output=_cdp("dist-sw1.example.com", "10.0.0.2", "Gi0/1", "Gi0/2"),
        device_host="10.0.0.1",
    )
    dist = _cdp_run(
        store,
        "lab-dist-01",
        output=_cdp("core-sw1.example.com", "10.0.0.1", "Gi0/2", "Gi0/1"),
        device_host="10.0.0.2",
    )

    out = _call(store, "render_topology", {"handles": [core, dist]})

    assert out.proposal["counts"] == {"devices": 2, "links": 1}


def test_a_neighbour_with_an_address_and_no_name_is_drawn(store) -> None:
    handle = _cdp_run(store, output=LLDP_WITHOUT_NAME, command="show lldp neighbors detail")

    out = _call(store, "render_topology", {"handles": [handle]})

    assert out.proposal["counts"] == {"devices": 2, "links": 1}
    assert "unnamed device" in _stored(store, out).text


def test_a_layer_3_handle_is_named_as_the_wrong_kind(store) -> None:
    handle = _cdp_run(store, output="", command="show ip ospf neighbor")

    out = _call(store, "render_topology", {"handles": [handle]})

    assert out.is_error and "layer 3" in out.content


def test_depth_zero_draws_the_seed(store) -> None:
    out = _call(store, "render_walk_topology", {"run_id": 7, "max_depth": 0})

    assert out.proposal["counts"] == {"devices": 1, "links": 0}
    assert 'n1["core1"]' in _stored(store, out).text


def test_a_walk_diagram_remembers_its_run(store) -> None:
    out = _call(store, "render_walk_topology", {"run_id": 7})

    assert _stored(store, out).meta["run_id"] == 7

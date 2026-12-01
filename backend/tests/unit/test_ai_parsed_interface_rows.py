"""The refusals the two interface-summary tools share, pinned word for word (AT6-02)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import pytest
from _ai_helpers import InMemoryResultBackend

from services.ai_assistant.data_sharing import DataClass, SharingPolicy
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.results.store import ResultStore, StoredResult
from services.ai_assistant.tools import parsed_interface_rows as pir
from services.ai_assistant.tools.base import Tool, ToolContext, ToolOutput
from services.ai_assistant.tools.interface_error_tools import build_interface_error_tools
from services.ai_assistant.tools.interface_utilization_tools import (
    build_interface_utilization_tools,
)
from services.ai_assistant.tools.result_tools import RESULT_STORE_KEY

USER = 4
BUILDERS = [build_interface_error_tools, build_interface_utilization_tools]


def _row(name: str) -> dict[str, Any]:
    return {
        "_command": "show interfaces",
        "interface": name,
        "crc": "1",
        "input_rate": "1000",
        "output_rate": "2000",
        "bandwidth": "100000 Kbit",
    }


def _call(build: Callable[[], tuple[Tool, ...]], stored: StoredResult, **args: Any) -> ToolOutput:
    store = ResultStore(InMemoryResultBackend())
    handle = asyncio.run(store.put(USER, stored))
    ctx = ToolContext(
        user_id=USER,
        redactor=Redactor(),
        extras={RESULT_STORE_KEY: store},
        sharing=SharingPolicy(content=True),
    )
    (tool,) = build()
    return asyncio.run(tool.handler(ctx, tool.input_model(handle=handle, **args)))


def _parsed(rows: list[dict[str, Any]]) -> StoredResult:
    return StoredResult(
        kind="parsed_output",
        data_classes=frozenset({DataClass.CONTENT}),
        rows=rows,
        meta={"parser": "textfsm"},
    )


@pytest.mark.parametrize("build", BUILDERS)
def test_a_raw_output_handle_gets_the_not_parsed_sentence(build) -> None:
    raw = StoredResult(
        kind="device_command", data_classes=frozenset({DataClass.CONTENT}), text="Eth0/0 is up"
    )
    out = _call(build, raw)
    assert out.is_error
    assert out.content == (
        "This handle does not hold parsed rows. Run 'show interfaces' with "
        "propose_device_command and parser 'textfsm', or call "
        "parse_command_output(handle, 'textfsm') on the stored output, and use the parsed handle."
    )


@pytest.mark.parametrize("build", BUILDERS)
def test_rows_without_interfaces_get_the_no_interface_sentence(build) -> None:
    out = _call(build, _parsed([{"_command": "show version", "hostname": "r1"}]))
    assert out.is_error
    assert out.content == (
        "The parsed rows have no interface rows (a column 'interface'): the command did not "
        "parse, or it was not 'show interfaces'. Run 'show interfaces' with parser 'textfsm'."
    )


@pytest.mark.parametrize("build", BUILDERS)
def test_a_clashing_abbreviation_gets_the_ambiguity_sentence(build) -> None:
    out = _call(build, _parsed([_row("Serial0/1"), _row("Service-Engine0/1")]), interface="Se0/1")
    assert out.is_error
    assert out.content in {
        f"That name fits more than one type of interface ({names}). Ask the user, or pass the "
        "full interface name."
        for names in ("Serial0/1, Service-Engine0/1", "Service-Engine0/1, Serial0/1")
    }


@pytest.mark.parametrize("build", BUILDERS)
def test_an_unknown_name_gets_the_no_match_sentence(build) -> None:
    out = _call(build, _parsed([_row("Ethernet0/0"), _row("Ethernet0/1")]), interface="Gi9/9")
    assert out.is_error
    assert out.content == (
        "No interface in the output matches that name. The output has 2 interfaces; check the "
        "name or omit 'interface'."
    )


def test_the_ambiguity_sentence_names_at_most_ten_interfaces() -> None:
    names = [f"Type{i}0/1" for i in range(12)]
    text = pir.ambiguous_name(names)
    assert "Type90/1" in text and "Type100/1" not in text

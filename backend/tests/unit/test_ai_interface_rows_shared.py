"""The load and the refusals the two interface-summary tools share (WP-8, AT6-02).

Exact sentences, because the model reads them and both tools used to carry their own copy.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from _ai_helpers import InMemoryResultBackend

from services.ai_assistant import interface_errors as ie
from services.ai_assistant.data_sharing import DataClass, SharingPolicy
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.results.access import RESULT_STORE_KEY
from services.ai_assistant.results.store import ResultStore, StoredResult
from services.ai_assistant.tools import interface_error_tools as errors_tools
from services.ai_assistant.tools import interface_utilization_tools as util_tools
from services.ai_assistant.tools import parsed_interface_rows as shared
from services.ai_assistant.tools.base import ToolContext

USER = 7
NO_COUNTERS = [{"_command": "show interfaces", "interface": "e1", "speed": "10G", "mtu": "1500"}]


@pytest.fixture
def store() -> ResultStore:
    return ResultStore(InMemoryResultBackend())


def _put(store: ResultStore, rows: list[dict[str, Any]], kind: str = "parsed_output") -> str:
    return asyncio.run(
        store.put(
            USER,
            StoredResult(kind, frozenset({DataClass.CONTENT}), rows=rows, meta={"parser": "x"}),
        )
    )


def _ctx(store: ResultStore) -> ToolContext:
    return ToolContext(
        user_id=USER,
        redactor=Redactor(),
        extras={RESULT_STORE_KEY: store},
        sharing=SharingPolicy(content=True),
    )


def _errors(store: ResultStore, handle: str):
    (tool,) = errors_tools.build_interface_error_tools()
    return asyncio.run(tool.handler(_ctx(store), tool.input_model(handle=handle)))


def _util(store: ResultStore, handle: str):
    (tool,) = util_tools.build_interface_utilization_tools()
    return asyncio.run(tool.handler(_ctx(store), tool.input_model(handle=handle)))


@pytest.mark.parametrize("call", [_errors, _util], ids=["errors", "utilization"])
def test_rows_of_another_kind_are_not_parsed_interface_rows(call, store) -> None:
    handle = _put(store, [{"interface": "e1"}], kind="neighbors")

    out = call(store, handle)

    assert out.is_error and out.content == shared.NOT_PARSED_ROWS


@pytest.mark.parametrize("call", [_errors, _util], ids=["errors", "utilization"])
def test_parsed_rows_without_interface_rows_say_so(call, store) -> None:
    handle = _put(store, [{"_command": "show version", "hostname": "r1"}])

    out = call(store, handle)

    assert out.is_error and out.content == shared.NO_INTERFACE_ROWS


def test_no_known_counter_lists_the_template_columns(store) -> None:
    out = _errors(store, _put(store, NO_COUNTERS))

    assert out.is_error
    assert out.content == (
        f"None of the error or drop counters this tool knows ({', '.join(ie.ALL_COUNTERS)}) is in "
        "the parsed rows, so nothing can be said about errors. The template of this platform has "
        "the columns: _command, interface, mtu, speed."
    )


def test_no_rate_column_lists_the_template_columns(store) -> None:
    out = _util(store, _put(store, NO_COUNTERS))

    assert out.is_error
    assert out.content == (
        "None of the rate columns this tool knows (input_rate, output_rate, bandwidth_input_rate, "
        "bandwidth_output_rate) is in the parsed rows, so nothing can be said about traffic. The "
        "template has the columns: _command, interface, mtu, speed."
    )


def test_the_column_list_is_cut_at_the_shared_limit(store) -> None:
    wide = {"interface": "e1", **{f"col{n:03d}": "x" for n in range(shared.MAX_COLUMNS_SHOWN + 5)}}

    out = _util(store, _put(store, [wide]))

    assert "col059" in out.content and "col060" not in out.content

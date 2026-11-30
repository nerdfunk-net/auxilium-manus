"""``tools/controller_common``: the source part both controller families share (H5)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from _ai_helpers import tool_context

from services.ai_assistant.controller_reader import BudgetExceededError
from services.ai_assistant.tools.base import ToolOutput
from services.ai_assistant.tools.controller_common import (
    Controller,
    all_failed,
    none_read,
    read_each,
    sources_or_error,
)


class Denied(Exception):
    pass


class Missing(Exception):
    pass


class Broken(Exception):
    pass


class SourceDown(Exception):
    pass


class Special(Exception):
    pass


def _answer(text: str) -> ToolOutput:
    return ToolOutput(text, is_error=True)


CONTROLLER = Controller(
    reader_key="reader",
    audit_kind="thing",
    subject="The thing",
    access_error=Denied,
    not_configured_error=Missing,
    unusable_error=Broken,
    not_configured=_answer("none configured"),
    unusable=_answer("none usable"),
    no_access=_answer("no access"),
    rate_limited=_answer("too many"),
    unknown_source="No usable source '{only}'.",
    failure_sentence=lambda exc: f"failed ({type(exc).__name__})",
    source_errors=(SourceDown,),
)


def _source(source_id: str) -> Any:
    return SimpleNamespace(source_id=source_id)


class Reader:
    def __init__(self, error: Exception | None = None, sources: tuple[Any, ...] = ()) -> None:
        self.error, self._sources, self.asked = error, sources, []

    async def sources(self, *, only: str | None = None, cost: int = 1):
        self.asked.append((only, cost))
        if self.error is not None:
            raise self.error
        return self._sources


@pytest.mark.parametrize(
    ("error", "sentence"),
    [
        (Missing(), "none configured"),
        (Broken(), "none usable"),
        (Denied(), "no access"),
        (BudgetExceededError(), "too many"),
    ],
)
def test_each_reader_error_is_the_family_sentence(error: Exception, sentence: str) -> None:
    ctx = tool_context({"reader": Reader(error)})

    out = asyncio.run(sources_or_error(ctx, CONTROLLER))

    assert isinstance(out, ToolOutput) and out.is_error and out.content == sentence


def test_the_reader_gets_the_named_source_and_the_cost_and_an_unknown_one_is_an_error() -> None:
    reader = Reader(sources=())
    ctx = tool_context({"reader": reader})

    out = asyncio.run(sources_or_error(ctx, CONTROLLER, only="fab9", cost=3))

    assert reader.asked == [("fab9", 3)]
    assert isinstance(out, ToolOutput) and out.content == "No usable source 'fab9'."


def test_read_each_keeps_source_order_whatever_finishes_first() -> None:
    async def read(source: Any) -> str:
        await asyncio.sleep(0.02 if source.source_id == "a" else 0)
        return source.source_id

    results, errors = asyncio.run(read_each(CONTROLLER, [_source("a"), _source("b")], read))

    assert results == ["a", "b"] and errors == []


def test_read_each_gives_known_and_source_errors_their_sentence() -> None:
    async def read(source: Any) -> str:
        if source.source_id == "special":
            raise Special
        if source.source_id == "down":
            raise SourceDown("upstream text that must not show")
        return source.source_id

    sources = [_source("ok"), _source("special"), _source("down")]
    results, errors = asyncio.run(
        read_each(CONTROLLER, sources, read, known={Special: "not available here"})
    )

    assert results == ["ok"]
    assert errors == [
        {"source_id": "special", "error": "not available here"},
        {"source_id": "down", "error": "failed (SourceDown)"},
    ]


def test_a_programming_error_is_not_turned_into_a_source_error() -> None:
    async def read(source: Any) -> str:
        raise KeyError("bug")

    with pytest.raises(KeyError):
        asyncio.run(read_each(CONTROLLER, [_source("a")], read))


def test_none_read_and_all_failed_name_every_source() -> None:
    errors = [{"source_id": "a", "error": "x."}, {"source_id": "b", "error": "y."}]

    assert none_read(CONTROLLER, errors).content == (
        "The thing could not be read. source 'a': x.; source 'b': y."
    )
    assert all_failed(CONTROLLER, found=False, errors=errors, sources=2, verb="searched") == (
        none_read(CONTROLLER, errors, verb="searched")
    )
    assert all_failed(CONTROLLER, found=False, errors=errors[:1], sources=2) is None
    assert all_failed(CONTROLLER, found=True, errors=errors, sources=2) is None


def test_each_source_a_call_reads_is_an_audit_ref_by_id() -> None:
    ctx = tool_context({"reader": Reader(sources=(_source("a"), _source("b")))})

    asyncio.run(sources_or_error(ctx, CONTROLLER))

    assert ctx.audit_refs == {"thing:a", "thing:b"}


def test_no_audit_ref_without_a_source() -> None:
    for reader in (Reader(Denied()), Reader(sources=())):
        ctx = tool_context({"reader": reader})
        asyncio.run(sources_or_error(ctx, CONTROLLER, only="x"))
        assert ctx.audit_refs == set()

"""``DbGlossaryReader``: one kind's entries, read in a short-lived session (no permission by design:
the glossary steers the model and only an admin edits it, ``doc/claude/auth.md``)."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from typing import Any

import pytest

from services.ai_assistant import glossary_reader as module
from services.ai_assistant.glossary_reader import DbGlossaryReader


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str]]:
    calls: list[tuple[str, str, str]] = []
    sessions: list[object] = []

    class FakeService:
        def __init__(self, db: object) -> None:
            assert db is sessions[-1]  # the reader's own session

        def lookup(self, kind: str, term: str) -> list[dict[str, Any]]:
            calls.append(("lookup", kind, term))
            return [{"term": term, "kind": kind}]

        def suggest(self, kind: str, term: str) -> list[str]:
            calls.append(("suggest", kind, term))
            return [f"{term}s"]

    @contextmanager
    def session():
        sessions.append(object())
        yield sessions[-1]

    monkeypatch.setattr(module, "SessionLocal", session)
    monkeypatch.setattr(module, "GlossaryService", FakeService)
    return calls


def test_lookup_and_suggest_ask_only_for_the_readers_kind(asked) -> None:
    reader = DbGlossaryReader("workflow_step")

    assert asyncio.run(reader.lookup("switch")) == [{"term": "switch", "kind": "workflow_step"}]
    assert asyncio.run(reader.suggest("switch")) == ["switchs"]
    assert asked == [("lookup", "workflow_step", "switch"), ("suggest", "workflow_step", "switch")]

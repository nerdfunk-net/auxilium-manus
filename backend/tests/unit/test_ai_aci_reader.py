"""``DbAciReader`` checks ``sources.aci:read`` on every call, before it builds a source."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import pytest

from services.ai_assistant import aci_reader as module
from services.ai_assistant.aci_reader import (
    AciAccessError,
    AciNotConfiguredError,
    AciSourcesUnusableError,
    DbAciReader,
)
from services.ai_assistant.controller_reader import BudgetExceededError

BUILDERS = ("device", "details", "endpoint", "subnet", "policy")


class FakeConfig:
    def __init__(self, rows: list[dict[str, Any]], broken: set[str]) -> None:
        self.rows, self.broken, self.resolved = rows, broken, []

    def list_sources(self) -> list[dict[str, Any]]:
        return self.rows

    def resolve_credentials(self, source_id: str) -> SimpleNamespace:
        self.resolved.append(source_id)
        if source_id in self.broken:
            raise RuntimeError("credential secret-detail")
        return SimpleNamespace(base_url=f"https://{source_id}", login_name="u", password="p")


@pytest.fixture
def wired(monkeypatch):
    state: dict[str, Any] = {
        "allowed": True,
        "checked": [],
        "configs": [],
        "built": [],
        "rows": [{"source_id": "fab1"}, {"source_id": "fab2"}],
        "broken": set(),
    }

    class FakeRbac:
        def __init__(self, db: Any) -> None:
            pass

        def has_permission(self, user_id: int, resource: str, action: str) -> bool:
            state["checked"].append((user_id, resource, action))
            return state["allowed"]

    @contextmanager
    def session():
        yield object()

    def config_service(db: Any) -> FakeConfig:
        config = FakeConfig(state["rows"], state["broken"])
        state["configs"].append(config)
        return config

    def builder(kind: str):
        def build(credentials: Any) -> str:
            state["built"].append((kind, credentials.base_url))
            return f"{kind}:{credentials.base_url}"

        return build

    factory = SimpleNamespace(
        build_aci_source_config_service=config_service,
        **{f"build_aci_{kind}_service": builder(kind) for kind in BUILDERS},
    )
    monkeypatch.setattr(module, "RBACService", FakeRbac)
    monkeypatch.setattr(module, "SessionLocal", session)
    monkeypatch.setattr(module, "service_factory", factory)
    return state


def test_every_call_checks_the_permission_and_builds_the_sources(wired) -> None:
    reader = DbAciReader(7)

    first = asyncio.run(reader.sources())
    second = asyncio.run(reader.sources())

    assert wired["checked"] == [(7, "sources.aci", "read")] * 2
    assert [s.source_id for s in first] == ["fab1", "fab2"] == [s.source_id for s in second]
    assert first[0].devices == "device:https://fab1" and first[1].policy == "policy:https://fab2"
    assert first[0].cache_key.startswith("fab1:") and first[0].cache_key != first[1].cache_key


def test_without_the_permission_no_source_is_built(wired) -> None:
    wired["allowed"] = False

    with pytest.raises(AciAccessError):
        asyncio.run(DbAciReader(7).sources())

    assert wired["checked"] == [(7, "sources.aci", "read")]
    assert wired["configs"] == [] and wired["built"] == []


def test_an_unusable_source_is_skipped_and_none_left_is_its_own_error(wired) -> None:
    wired["broken"] = {"fab1"}
    assert [s.source_id for s in asyncio.run(DbAciReader(7).sources())] == ["fab2"]

    wired["broken"] = {"fab1", "fab2"}
    with pytest.raises(AciSourcesUnusableError):
        asyncio.run(DbAciReader(7).sources())

    wired["rows"] = []
    with pytest.raises(AciNotConfiguredError):
        asyncio.run(DbAciReader(7).sources())


# -- the per-user budget lives in the reader (AT8-02, D4-f) ------------------------------------


def _left(user_id: int = 7) -> int:
    """Slots the user still has, by spending them one by one (the test limiter is in-memory)."""
    reader, spent = DbAciReader(user_id), 0
    while asyncio.run(reader.charge(1)):
        spent += 1
    return spent


def test_each_apic_a_call_reads_costs_its_own_slots(wired) -> None:
    reader = DbAciReader(7)

    both = asyncio.run(reader.sources(cost=2))
    one = asyncio.run(reader.sources(only="fab2", cost=2))

    assert [s.source_id for s in both] == ["fab1", "fab2"] and [s.source_id for s in one] == [
        "fab2"
    ]
    assert _left() == module.BUDGET.attempts - 2 * 2 - 2


def test_an_unknown_source_costs_nothing(wired) -> None:
    assert asyncio.run(DbAciReader(7).sources(only="nope", cost=5)) == ()
    assert _left() == module.BUDGET.attempts


def test_without_the_permission_nothing_is_charged(wired) -> None:
    wired["allowed"] = False

    with pytest.raises(AciAccessError):
        asyncio.run(DbAciReader(7).sources(cost=3))
    wired["allowed"] = True
    assert _left() == module.BUDGET.attempts


def test_a_call_that_does_not_fit_is_refused_and_spends_nothing(wired) -> None:
    reader = DbAciReader(7)
    asyncio.run(reader.sources(cost=module.BUDGET.attempts // 2 - 1))  # two sources: all but 2

    with pytest.raises(BudgetExceededError):
        asyncio.run(reader.sources(cost=2))  # needs 4
    assert _left() == 2

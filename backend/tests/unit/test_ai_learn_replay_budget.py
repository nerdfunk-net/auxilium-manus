"""``compare_bgp_learns(detail=true)``: the replay budget and the sibling cancel (AT7-08, D4-d).

A detail comparison replays both readings through the pyATS shim, which has two slots for all
users. ``ai-learn-replay`` allows 4 replays per 10 minutes per user, one slot per replay (two
comparisons). The slots are charged after every local check (a comparison that cannot be replayed
costs nothing) and before the first replay. A spent budget degrades the model diff like a failed
replay does: the record comparison stays. When one replay fails the other is cancelled.
"""

from __future__ import annotations

import asyncio
import json
import time

import pytest
from _ai_helpers import InMemoryResultBackend

from services.ai_assistant.controller_reader import Budget
from services.ai_assistant.output_parser import ParserUnavailableError
from services.ai_assistant.results.store import ResultStore
from services.ai_assistant.tools import bgp_learn_tools as module
from tests.unit.test_ai_bgp_learn import (
    FLAPPED,
    UP,
    USER,
    TaggedGenie,
    _compare,
    _tagged_run,
)


@pytest.fixture
def store() -> ResultStore:
    return ResultStore(InMemoryResultBackend())


def _left() -> int:
    spent = 0
    while asyncio.run(module.REPLAY_BUDGET.charge(USER, 1)):
        spent += 1
    return spent


def _detail(store, genie, **meta):
    return _compare(
        store, genie, _tagged_run(store, "a", **meta), _tagged_run(store, "b", **meta), detail=True
    )


def test_the_budget_is_four_replays_in_ten_minutes_in_its_own_bucket() -> None:
    budget = module.REPLAY_BUDGET
    assert (budget.bucket, budget.attempts, budget.window_seconds) == ("ai-learn-replay", 4, 600)


def test_a_detail_comparison_costs_one_slot_per_replay(store) -> None:
    _detail(store, TaggedGenie({"a": UP, "b": FLAPPED}))
    assert _left() == module.REPLAY_BUDGET.attempts - 2


def test_the_third_comparison_is_refused_but_the_record_comparison_stays(store) -> None:
    genie = TaggedGenie({"a": UP, "b": FLAPPED})
    for _i in range(2):
        assert json.loads(_detail(store, genie).content)["model_diff"]["available"] is True
    replays, diffs = list(genie.replays), list(genie.diffs)

    out = _detail(store, genie)

    body = json.loads(out.content)
    assert not out.is_error and body["rows"]  # the comparison of the records is still there
    assert body["model_diff"] == {"available": False, "reason": module.REPLAY_RATE_LIMITED_TEXT}
    assert "counts against the budget" in module.REPLAY_RATE_LIMITED_TEXT
    assert genie.replays == replays and genie.diffs == diffs  # nothing reached the shim


def test_a_comparison_without_detail_costs_nothing(store) -> None:
    for _i in range(5):
        _compare(
            store,
            TaggedGenie({"a": UP, "b": FLAPPED}),
            _tagged_run(store, "a"),
            _tagged_run(store, "b"),
        )
    assert _left() == module.REPLAY_BUDGET.attempts


def test_a_comparison_that_cannot_be_replayed_costs_nothing(store, monkeypatch) -> None:
    def no_model(**_kwargs):
        raise module.UnsupportedPlatformError("x", "y")

    monkeypatch.setattr(module, "resolve_pyats_os", no_model)
    out = _detail(store, TaggedGenie({"a": UP, "b": FLAPPED}))
    assert json.loads(out.content)["model_diff"]["reason"] == "The platform has no Genie model"
    refused = _compare(store, None, _tagged_run(store, "a"), _tagged_run(store, "b"), detail=True)
    assert refused.is_error  # no Genie
    assert _left() == module.REPLAY_BUDGET.attempts


def test_a_failed_replay_still_cost_its_slots(store) -> None:
    _detail(store, TaggedGenie({"a": UP, "b": FLAPPED}, replay_error=True))
    assert _left() == module.REPLAY_BUDGET.attempts - 2


def test_the_bucket_is_not_shared_with_the_parse_budget(store) -> None:
    for _i in range(module.REPLAY_BUDGET.attempts):
        asyncio.run(module.REPLAY_BUDGET.charge(USER, 1))
    other = Budget(bucket="ai-parse", attempts=12, window_seconds=60)
    assert asyncio.run(other.charge(USER, 12))


# -- the sibling replay is cancelled when the other fails ---------------------------------------


class _SlowSibling(TaggedGenie):
    """The first replay fails at once; the second would run for five seconds."""

    def __init__(self) -> None:
        super().__init__({"a": UP, "b": FLAPPED})
        self.started: list[str] = []
        self.cancelled: list[str] = []

    async def learn_replay(self, os_name, feature, outputs):
        tag = outputs[0][1].split(":", 1)[0]
        self.started.append(tag)
        if tag == "a":
            await asyncio.sleep(0)
            raise ParserUnavailableError("The pyATS service could not parse the output")
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            self.cancelled.append(tag)
            raise
        return {}


def test_when_one_replay_fails_the_other_is_cancelled(store) -> None:
    genie = _SlowSibling()

    started = time.monotonic()
    out = _detail(store, genie)
    assert time.monotonic() - started < 2  # the sibling was not waited for

    assert sorted(genie.started) == ["a", "b"] and genie.cancelled == ["b"]
    assert json.loads(out.content)["model_diff"] == {
        "available": False,
        "reason": "The pyATS service could not parse the output",
    }


def test_the_sibling_is_cancelled_before_the_failure_is_reported() -> None:
    """In one event loop: a sibling left running is cancelled only when the loop closes."""
    genie = _SlowSibling()

    async def scenario() -> None:
        with pytest.raises(ParserUnavailableError):
            await module._replay_both(genie, "iosxe", [("c", "a: x")], [("c", "b: x")])  # noqa: SLF001
        assert genie.cancelled == ["b"]  # already, not at loop shutdown

    asyncio.run(scenario())

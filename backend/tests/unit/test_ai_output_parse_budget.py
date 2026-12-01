"""``parse_command_output`` has a per-user budget of its own (AT6-04, D4-d).

``ai-parse``, 12 a minute: TextFSM runs in a killable child process and Genie goes to the shared
pyATS shim, so a loop of parse calls is not free. One slot per call, charged after the handle,
the content opt-in and the Genie gates (a call that is refused there costs nothing) and before
anything is parsed.
"""

from __future__ import annotations

import asyncio

import pytest
from _ai_helpers import FakeGenie, InMemoryResultBackend

from services.ai_assistant.controller_reader import Budget
from services.ai_assistant.results.store import ResultStore
from services.ai_assistant.tools import output_parse_tools as opt
from tests.unit.test_ai_output_parse_tool import META, USER, _call, _ctx, _put


@pytest.fixture
def store() -> ResultStore:
    return ResultStore(InMemoryResultBackend())


def _left(user_id: int = USER) -> int:
    spent = 0
    while asyncio.run(opt.PARSE_BUDGET.charge(user_id, 1)):
        spent += 1
    return spent


def test_the_budget_is_twelve_a_minute_in_its_own_bucket() -> None:
    budget = opt.PARSE_BUDGET
    assert (budget.bucket, budget.attempts, budget.window_seconds) == ("ai-parse", 12, 60)


def test_a_parse_costs_one_slot(store) -> None:
    handle = _put(store)
    for _i in range(3):
        assert not _call(_ctx(store), handle=handle, parser="textfsm").is_error
    assert _left() == opt.PARSE_BUDGET.attempts - 3


def test_a_call_over_the_budget_is_refused_and_parses_nothing(store) -> None:
    genie = FakeGenie()
    handle = _put(store)
    for _i in range(opt.PARSE_BUDGET.attempts):
        _call(_ctx(store, genie=genie), handle=handle, parser="genie")
    sent = len(genie.calls)

    out = _call(_ctx(store, genie=genie), handle=handle, parser="genie")

    assert out.is_error and out.content == opt.RATE_LIMITED_TEXT
    assert "counts against the budget" in out.content
    assert len(genie.calls) == sent  # nothing went to the pyATS shim
    assert asyncio.run(store.get(USER, handle)) is not None  # and nothing was stored or lost


@pytest.mark.parametrize(
    "refused",
    [
        pytest.param(lambda s: dict(handle="nope", parser="textfsm"), id="unknown handle"),
        pytest.param(lambda s: dict(handle=_put(s), parser="textfsm", command="x"), id="command"),
        pytest.param(lambda s: dict(handle=_put(s), parser="genie"), id="no genie parser"),
        pytest.param(
            lambda s: dict(handle=_put(s, meta={**META, "parser": "textfsm"}), parser="genie"),
            id="genie not approved",
        ),
        pytest.param(
            lambda s: dict(handle=_put(s, kind="parsed_output"), parser="textfsm"),
            id="not a device output",
        ),
    ],
)
def test_a_call_refused_by_a_gate_costs_nothing(store, refused) -> None:
    for _i in range(opt.PARSE_BUDGET.attempts + 3):
        assert _call(_ctx(store), **refused(store)).is_error
    assert _left() == opt.PARSE_BUDGET.attempts


def test_without_the_content_opt_in_nothing_is_charged(store) -> None:
    handle = _put(store)
    for _i in range(opt.PARSE_BUDGET.attempts + 3):
        out = _call(_ctx(store, content=False), handle=handle, parser="textfsm")
        assert "not_shared" in out.content  # the switch answered, nothing was parsed
    assert _left() == opt.PARSE_BUDGET.attempts


def test_users_have_their_own_budget_and_it_is_not_shared_with_another_tool(store) -> None:
    handle = _put(store)
    for _i in range(opt.PARSE_BUDGET.attempts):
        _call(_ctx(store), handle=handle, parser="textfsm")
    assert _left(user_id=USER + 1) == opt.PARSE_BUDGET.attempts
    other = Budget(bucket="ai-learn-replay", attempts=4, window_seconds=600)
    assert asyncio.run(other.charge(USER, 4))

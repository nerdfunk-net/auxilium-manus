"""Report queries of Ask the Net share the REST budget (AT9a-06, D4-c).

``DbReportReader._run`` charges one slot of ``reports-query`` (60 per minute, the bucket of
``POST /reports/sources/{id}/query``) after the permission, before the query. The catalog and the
checks of a proposal read no rows through it and cost nothing.
"""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from typing import Any

import pytest

import service_factory
from models.reports import QueryResult, ReportQuery
from services.ai_assistant import report_reader as module
from services.ai_assistant.controller_reader import BudgetExceededError
from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.providers.base import ToolCall
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.report_reader import (
    BUDGET_ATTEMPTS,
    BUDGET_BUCKET,
    BUDGET_WINDOW_SECONDS,
    DbReportReader,
    ReportAccessError,
)
from services.ai_assistant.tools.base import Toolbox, ToolContext
from services.ai_assistant.tools.report_general_tools import (
    REPORTS_GENERAL_KEY,
    GeneralReportsState,
    build_general_report_tools,
)
from services.ai_assistant.tools.report_shared import BUDGET_REFUSAL
from services.ai_assistant.tools.report_tools import REPORT_TOOLS, ReportsState

QUERY = ReportQuery(source="report_data", dataset="devices")
EMPTY = QueryResult(columns=[], rows=[])


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state: dict[str, Any] = {"allowed": True, "ran": 0}

    @contextmanager
    def session():
        yield object()

    class Rbac:
        def __init__(self, db: Any) -> None:
            pass

        def has_permission(self, *_a: Any) -> bool:
            return state["allowed"]

    class Service:
        def __init__(self, db: Any, *, actor_user_id: int) -> None:
            pass

        def run(self, source: str, query: Any) -> QueryResult:
            state["ran"] += 1
            return EMPTY

        def validate(self, source: str, query: Any) -> None:
            state["ran"] += 1

    monkeypatch.setattr(module, "SessionLocal", session)
    monkeypatch.setattr(module, "RBACService", Rbac)
    monkeypatch.setattr(module, "ReportQueryService", Service)
    return state


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _left(user_id: int = 5) -> int:
    """Slots of the REST bucket still free, spent one by one (the test limiter is in-memory)."""
    limiter = service_factory.build_user_rate_limiter(
        BUDGET_BUCKET, BUDGET_ATTEMPTS, BUDGET_WINDOW_SECONDS
    )
    spent = 0
    while True:
        try:
            limiter.check(f"{BUDGET_BUCKET}:{user_id}")
        except Exception:  # noqa: BLE001 - RateLimitExceededError; any refusal ends the count
            return spent
        spent += 1


def test_the_budget_is_the_rest_query_bucket() -> None:
    from routers import reports

    assert (BUDGET_BUCKET, BUDGET_ATTEMPTS, BUDGET_WINDOW_SECONDS) == ("reports-query", 60, 60)
    assert reports._QUERY_BUDGET.__name__ == f"rate_limited_{BUDGET_BUCKET}"  # noqa: SLF001


def test_a_query_costs_one_slot(wired) -> None:
    reader = DbReportReader(5, "report_data")
    for _i in range(3):
        _run(reader.run_query(QUERY))
    assert _left() == BUDGET_ATTEMPTS - 3


def test_a_query_over_the_budget_is_refused_and_not_run(wired) -> None:
    reader = DbReportReader(5, "report_data")
    for _i in range(BUDGET_ATTEMPTS):
        _run(reader.run_query(QUERY))
    ran = wired["ran"]

    with pytest.raises(BudgetExceededError):
        _run(reader.run_query(QUERY))
    assert wired["ran"] == ran


def test_without_the_permission_nothing_is_charged(wired) -> None:
    wired["allowed"] = False
    reader = DbReportReader(5, "report_data")
    for _i in range(BUDGET_ATTEMPTS + 3):
        with pytest.raises(ReportAccessError):
            _run(reader.run_query(QUERY))
    assert _left() == BUDGET_ATTEMPTS


def test_a_query_the_pinned_page_does_not_allow_is_not_charged(wired) -> None:
    from services.reports.errors import ReportQueryError

    reader = DbReportReader(5, "nautobot", pin_source=True)
    with pytest.raises(ReportQueryError):
        _run(reader.run_query(QUERY))
    assert _left() == BUDGET_ATTEMPTS


def test_validating_a_proposal_and_the_catalog_cost_nothing(wired) -> None:
    reader = DbReportReader(5, "report_data")
    for _i in range(5):
        _run(reader.validate_query(QUERY))
    assert _left() == BUDGET_ATTEMPTS


def test_rest_queries_and_assistant_queries_draw_on_one_budget(wired) -> None:
    # The literal name and numbers of ``routers/reports.py``, not the reader's constants.
    limiter = service_factory.build_user_rate_limiter("reports-query", 60, 60)
    for _i in range(60):  # what the REST dependency does per request
        limiter.check("reports-query:5")

    with pytest.raises(BudgetExceededError):
        _run(DbReportReader(5, "report_data").run_query(QUERY))


def test_users_have_their_own_budget(wired) -> None:
    for _i in range(BUDGET_ATTEMPTS):
        _run(DbReportReader(5, "report_data").run_query(QUERY))
    assert _left(user_id=6) == BUDGET_ATTEMPTS


# -- what the model is told --------------------------------------------------------------------


class _Spent:
    async def run_query(self, query: Any) -> Any:
        raise BudgetExceededError


def _call(box: Toolbox, name: str, **args: Any):
    return _run(box.execute(ToolCall("1", name, args)))


SHARING = SharingPolicy(inventory=True, addresses=True, content=True, report_data=True)


def test_the_page_tool_says_the_budget_is_spent() -> None:
    ctx = ToolContext(
        user_id=1,
        redactor=Redactor(),
        extras={"reports": ReportsState(reader=_Spent(), source_id="report_data")},  # type: ignore[arg-type]
        sharing=SHARING,
    )
    out = _call(Toolbox(list(REPORT_TOOLS), ctx), "preview_report_query", query=QUERY.model_dump())
    assert out.is_error and out.content == BUDGET_REFUSAL


def test_the_general_tool_says_the_budget_is_spent() -> None:
    ctx = ToolContext(
        user_id=1,
        redactor=Redactor(),
        extras={REPORTS_GENERAL_KEY: GeneralReportsState(reader=_Spent())},  # type: ignore[arg-type]
        sharing=SHARING,
    )
    box = Toolbox(build_general_report_tools(can_propose=False), ctx)
    out = _call(box, "preview_report_query", query=QUERY.model_dump())
    assert out.is_error and out.content == BUDGET_REFUSAL
    assert "counts against the budget" in out.content

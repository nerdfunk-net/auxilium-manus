"""``DbReportReader.list_reports``: the total, the limit and the queries it costs."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from core.models.base import Base
from core.models.report_definitions import ReportDefinition
from core.models.report_snapshots import ReportSnapshot
from core.models.templates import Template
from services.ai_assistant import report_reader as module
from services.ai_assistant.report_reader import DbReportReader
from services.auth.rbac_service import RBACService

SECTION = {"id": "s1", "title": "Per site", "text": None, "query": {"dataset": "inventory"}}


@pytest.fixture
def statements(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    monkeypatch.setattr(RBACService, "has_permission", lambda self, uid, res, act: True)
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(
        engine, tables=[Template.__table__, ReportDefinition.__table__, ReportSnapshot.__table__]
    )
    maker = sessionmaker(bind=engine)
    with maker() as db:
        db.add_all(ReportDefinition(name=f"Report {n}", sections=[SECTION]) for n in range(1, 5))
        db.commit()
        first = db.query(ReportDefinition).order_by(ReportDefinition.name).first()
        assert first is not None
        db.add_all(
            ReportSnapshot(
                name=f"snap {n}",
                status="complete",
                definition_id=first.id,
                content={},
            )
            for n in range(7)
        )
        db.commit()
    seen: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda _c, _cur, stmt, *_a: seen.append(stmt))
    monkeypatch.setattr(module, "SessionLocal", maker)
    return seen


def _snapshot_queries(statements: list[str]) -> int:
    selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    return sum(1 for s in selects if "FROM report_snapshots" in s and "count(" not in s.lower())


def test_the_listing_has_the_total_and_only_the_asked_number_of_reports(
    statements: list[str],
) -> None:
    listing = asyncio.run(DbReportReader(1, "report_data").list_reports(2))

    assert listing.total == 4
    assert [r["name"] for r in listing.reports] == ["Report 1", "Report 2"]
    assert listing.reports[0]["sections"] == [
        {"id": "s1", "title": "Per site", "dataset": "inventory"}
    ]
    assert len(listing.reports[0]["snapshots"]) == module.RECENT_SNAPSHOTS
    assert listing.reports[1]["snapshots"] == []


def test_snapshots_are_read_only_for_the_reports_that_are_listed(statements: list[str]) -> None:
    asyncio.run(DbReportReader(1, "report_data").list_reports(2))

    assert _snapshot_queries(statements) == 2


def test_a_limit_above_the_count_lists_everything(statements: list[str]) -> None:
    listing = asyncio.run(DbReportReader(1, "report_data").list_reports(50))

    assert listing.total == 4 and len(listing.reports) == 4
    assert _snapshot_queries(statements) == 4

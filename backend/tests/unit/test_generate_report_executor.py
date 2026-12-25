"""The generate-report step: snapshot of a saved report, handed on as files."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from core.models.base import Base
from core.models.report_data_records import ReportDataRecord
from core.models.report_datasets import ReportDataset
from core.models.report_definitions import ReportDefinition
from core.models.report_snapshots import ReportSnapshot
from core.models.templates import Template
from models.report_definitions import ReportDefinitionCreate, ReportSection
from models.reports import ReportQuery
from services.artifacts import InMemoryArtifactService
from services.reports.report_service import ReportService
from tests.unit._step_helpers import call_step, make_context, make_run
from workflow_steps.common.run_files import collect_run_files
from workflow_steps.generate_report import executor as step


@pytest.fixture
def sessions(monkeypatch: pytest.MonkeyPatch):
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    tables = (ReportDataRecord, ReportDataset, ReportDefinition, ReportSnapshot, Template)
    Base.metadata.create_all(engine, tables=[model.__table__ for model in tables])
    factory = sessionmaker(bind=engine)
    with factory() as db:
        db.add(ReportDataset(dataset="inventory", mode="device", field_names=["location"]))
        db.add(
            ReportDataRecord(
                device_name="sw1", dataset="inventory", data={"location": "dc1"}, collection_id="c1"
            )
        )
        db.commit()
    monkeypatch.setattr(step, "get_db_session", factory)
    monkeypatch.setattr(step, "_username", lambda db, user_id: "alice")
    monkeypatch.setattr(step, "first_missing_permission", lambda db, user_id, needed: None)
    yield factory
    engine.dispose()


def _report(factory, *, fields: tuple[str, ...] = ("location",)) -> int:
    with factory() as db:
        definition = ReportService(db).create_definition(
            ReportDefinitionCreate(
                name="Fleet",
                sections=[
                    ReportSection(
                        id=f"s{index}",
                        title=f"By {field}",
                        query=ReportQuery(dataset="inventory", select=[field]),
                    )
                    for index, field in enumerate(fields)
                ],
            ),
            actor_id=None,
        )
        return definition.id


def _config(report_id: int, **extra: Any) -> dict[str, Any]:
    return {"linked_reports": [{"report_id": report_id, "report_name": "Fleet"}], **extra}


def _run(config: dict[str, Any], artifacts: InMemoryArtifactService | None = None):
    [outcome] = asyncio.run(
        call_step(
            step.execute,
            config,
            make_context(),
            run=make_run(),
            artifact_service=artifacts or InMemoryArtifactService(),
        )
    )
    return outcome


def _snapshots(factory) -> list[ReportSnapshot]:
    with factory() as db:
        return list(db.scalars(select(ReportSnapshot)))


def test_generates_a_snapshot_and_hands_on_the_pdf_and_the_report_text(sessions) -> None:
    artifacts = InMemoryArtifactService()

    outcome = _run(_config(_report(sessions)), artifacts)

    assert outcome.name == "success"
    [snapshot] = _snapshots(sessions)
    assert (snapshot.generated_by, snapshot.status) == ("alice", "complete")
    pdf, body = collect_run_files(outcome.context)
    assert (pdf.role, pdf.name.endswith(".pdf")) == ("attachment", True)
    assert asyncio.run(artifacts.read_bytes(pdf.ref)).startswith(b"%PDF")
    assert body.role == "body"
    assert b"By location" in asyncio.run(artifacts.read_bytes(body.ref))


def test_csv_only(sessions) -> None:
    outcome = _run(_config(_report(sessions), create_pdf=False, create_csv=True))

    names = [f.name for f in collect_run_files(outcome.context) if f.role == "attachment"]
    assert [name.rsplit(".", 1)[1] for name in names] == ["csv"]


def test_a_partial_report_takes_the_failure_path_with_its_files(sessions) -> None:
    outcome = _run(_config(_report(sessions, fields=("location", "nope"))))

    assert outcome.name == "failure"
    assert "By nope" in outcome.summary
    assert [s.status for s in _snapshots(sessions)] == ["partial"]
    assert collect_run_files(outcome.context)


def test_a_missing_source_permission_generates_nothing(sessions, monkeypatch) -> None:
    monkeypatch.setattr(
        step, "first_missing_permission", lambda db, user_id, needed: "sources.nautobot:read"
    )

    outcome = _run(_config(_report(sessions)))

    assert outcome.name == "failure"
    assert outcome.failure.kind == "permission_denied"
    assert _snapshots(sessions) == []
    assert collect_run_files(outcome.context) == []


@pytest.mark.parametrize(
    "config",
    [{}, {"linked_reports": []}, _config(999), _config(1, create_pdf="ture")],
)
def test_unusable_config_raises(sessions, config) -> None:
    _report(sessions)

    with pytest.raises(ValueError):
        _run(config)

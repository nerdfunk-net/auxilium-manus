"""Report schedules: permissions, firing, delivery and cleanup.

The real service, generation and mailer run against SQLite; only the report query, the SMTP
send, Mattermost and Hatchet are fakes.
"""

from __future__ import annotations

import asyncio
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import service_factory
from core.domain_exceptions import AccessDeniedError, ValidationFailedError
from core.models.base import Base
from core.models.report_definitions import ReportDefinition
from core.models.report_schedules import ReportSchedule, ReportScheduleRun
from core.models.report_snapshots import ReportSnapshot
from core.models.templates import Template
from core.models.users import User
from models.mail import MailSettings
from models.report_schedules import (
    EmailDelivery,
    MattermostDelivery,
    ReportScheduleCreate,
    ReportScheduleUpdate,
)
from models.reports import QueryResult, ResultColumn
from repositories.report_schedules_repository import ReportSchedulesRepository
from services.auth.rbac_service import RBACService
from services.mail.errors import MailSendError
from services.mail.mail_service import MailService
from services.mattermost.common.exceptions import MattermostAPIError
from services.reports.errors import ReportQueryError
from services.reports.report_query_service import ReportQueryService
from services.reports.report_service import ReportService
from services.reports.scheduling import delivery, fire, schedule_service
from services.reports.scheduling.fire import prepare_execution
from services.reports.scheduling.schedule_service import ReportScheduleService

EMAIL = {"to": ["ops@example.org"], "attach_pdf": False, "attach_csv": True}
MATTERMOST = {
    "mattermost_source_id": "mm",
    "team_name": "net",
    "channel_name": "reports",
    "message": "{report_name} is ready ({generated_at})",
}
OWNER, OTHER = 1, 2


@pytest.fixture
def factory():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    tables = (User, ReportDefinition, ReportSnapshot, ReportSchedule, ReportScheduleRun, Template)
    Base.metadata.create_all(engine, tables=[model.__table__ for model in tables])
    make = sessionmaker(bind=engine)
    with make() as db:
        db.add_all(
            [
                User(id=OWNER, username="owner", password_hash="h", is_active=True),
                User(id=OTHER, username="other", password_hash="h", is_active=True),
                ReportDefinition(
                    id=1,
                    name="Fleet",
                    sections=[{"id": "s1", "title": "Devices", "query": {"dataset": "inventory"}}],
                ),
            ]
        )
        db.commit()
    yield make
    engine.dispose()


@pytest.fixture
def held(monkeypatch) -> set[str]:
    """The permissions every user holds; remove one to take it away."""
    permissions = {"reports:write", "reports:send", "mail:send", "sources.mattermost:read"}
    monkeypatch.setattr(
        RBACService, "has_permission", lambda self, uid, res, act: f"{res}:{act}" in permissions
    )
    monkeypatch.setattr(RBACService, "has_role", lambda self, uid, role: False)
    return permissions


@pytest.fixture
def engine_client(monkeypatch) -> MagicMock:
    client = MagicMock()
    client.crons.create.return_value = SimpleNamespace(id="cron-1")
    client.scheduled.create.return_value = SimpleNamespace(id="once-1")
    monkeypatch.setattr(schedule_service, "hatchet", client)
    monkeypatch.setattr(fire, "hatchet", client)
    return client


@pytest.fixture
def query(monkeypatch) -> MagicMock:
    run = MagicMock(
        return_value=QueryResult(
            columns=[ResultColumn(key="name", label="Name", type="string")], rows=[["sw1"]]
        )
    )
    monkeypatch.setattr(ReportQueryService, "run", lambda self, *a: run(*a))
    return run


@pytest.fixture
def mail(monkeypatch) -> MagicMock:
    send = MagicMock()
    settings = MailSettings(allowed_recipient_domains=["example.org"])
    monkeypatch.setattr(MailService, "settings", lambda self: settings)
    monkeypatch.setattr(MailService, "send", lambda self, **kwargs: send(**kwargs))
    return send


@pytest.fixture
def mattermost(monkeypatch) -> MagicMock:
    client = MagicMock()
    client.get_channel_by_name = AsyncMock(return_value={"id": "c1"})
    client.create_post = AsyncMock()
    monkeypatch.setattr(service_factory, "get_mattermost_app_service", lambda: client)
    monkeypatch.setattr(service_factory, "build_mattermost_source_config_service", MagicMock())
    return client


def _data(**overrides) -> ReportScheduleCreate:
    fields = {"definition_id": 1, "schedule_type": "cron", "cron_expression": "0 6 * * 1"}
    return ReportScheduleCreate.model_validate({**fields, **overrides})


def _create(factory, **overrides) -> int:
    with factory() as db:
        return ReportScheduleService(db).create(_data(**overrides), OWNER).id


def _fire(factory, schedule_id: int, engine_run_id: str = "e1") -> int | None:
    return prepare_execution(
        factory, schedule_id=schedule_id, execution_id=None, engine_run_id=engine_run_id
    )


def _execute(factory, schedule_id: int) -> ReportScheduleRun:
    run_id = _fire(factory, schedule_id)
    assert run_id is not None
    asyncio.run(delivery.execute_run(factory, schedule_id=schedule_id, run_id=run_id))
    with factory() as db:
        return db.get(ReportScheduleRun, run_id)


# -- create / edit -------------------------------------------------------------------------------


def test_create_registers_a_cron_trigger(factory, held, engine_client, mail) -> None:
    schedule_id = _create(factory, email=EMAIL)

    with factory() as db:
        row = db.get(ReportSchedule, schedule_id)
        assert (row.enabled, row.hatchet_cron_id, row.created_by_id) == (True, "cron-1", OWNER)
    assert engine_client.crons.create.call_args.kwargs["input"] == {"schedule_id": schedule_id}


@pytest.mark.parametrize(
    ("missing", "extra"),
    [
        ("reports:write", {}),
        ("mail:send", {"email": EMAIL}),
        ("reports:send", {"email": EMAIL}),
        ("sources.mattermost:read", {"mattermost": MATTERMOST}),
    ],
)
def test_create_needs_the_permission_of_what_it_does(
    factory, held, engine_client, mail, missing, extra
) -> None:
    held.discard(missing)

    with pytest.raises(ValidationFailedError, match=missing):
        _create(factory, **extra)
    engine_client.crons.create.assert_not_called()


def test_create_rejects_a_recipient_domain_that_is_not_allowed(
    factory, held, engine_client, mail
) -> None:
    with pytest.raises(ValidationFailedError, match="Not allowed"):
        _create(factory, email={"to": ["x@elsewhere.net"]})


def test_failed_registration_leaves_no_schedule(factory, held, engine_client) -> None:
    engine_client.crons.create.side_effect = RuntimeError("down")

    with pytest.raises(Exception):  # noqa: B017 - the sanitised HTTPException
        _create(factory)
    with factory() as db:
        assert ReportSchedulesRepository(db).list_with_report_name() == []


def test_update_can_remove_a_delivery_and_replaces_the_trigger(
    factory, held, engine_client, mail
) -> None:
    schedule_id = _create(factory, email=EMAIL, mattermost=MATTERMOST)

    with factory() as db:
        result = ReportScheduleService(db).update(
            schedule_id, ReportScheduleUpdate.model_validate({"email": None}), OWNER
        )

    assert result.email is None
    assert result.mattermost == MattermostDelivery(**MATTERMOST)
    engine_client.crons.delete.assert_called_once_with("cron-1")


def test_only_the_creator_may_change_delete_or_run(factory, held, engine_client) -> None:
    schedule_id = _create(factory)

    with factory() as db:
        service = ReportScheduleService(db)
        with pytest.raises(AccessDeniedError):
            service.delete(schedule_id, OTHER)
        with pytest.raises(AccessDeniedError):
            service.run_now(schedule_id, OTHER)
        with pytest.raises(AccessDeniedError):
            service.update(schedule_id, ReportScheduleUpdate(enabled=False), OTHER)


# -- firing --------------------------------------------------------------------------------------


def test_fire_disables_a_schedule_whose_creator_lost_a_permission(
    factory, held, engine_client, mail
) -> None:
    schedule_id = _create(factory, email=EMAIL)
    held.discard("mail:send")

    assert _fire(factory, schedule_id) is None

    with factory() as db:
        assert db.get(ReportSchedule, schedule_id).enabled is False
        [run] = ReportSchedulesRepository(db).list_runs(schedule_id, 10)
        assert run.status == "failed"
        assert "mail:send" in run.error


def test_a_second_delivery_of_the_same_fire_does_nothing(factory, held, engine_client) -> None:
    schedule_id = _create(factory)

    assert _fire(factory, schedule_id, "same") is not None
    assert _fire(factory, schedule_id, "same") is None


def test_a_one_time_schedule_is_consumed(factory, held, engine_client) -> None:
    schedule_id = _create(
        factory,
        schedule_type="once",
        cron_expression=None,
        run_at=datetime.now(UTC) + timedelta(hours=1),
    )

    assert _fire(factory, schedule_id) is not None
    with factory() as db:
        assert db.get(ReportSchedule, schedule_id).enabled is False


# -- delivery ------------------------------------------------------------------------------------


def test_complete_report_is_mailed_and_announced(
    factory, held, engine_client, query, mail, mattermost
) -> None:
    run = _execute(factory, _create(factory, email=EMAIL, mattermost=MATTERMOST))

    assert (run.status, run.emailed, run.posted, run.error) == ("success", True, True, None)
    assert run.snapshot_id is not None
    sent = mail.call_args.kwargs
    assert sent["recipients"] == ["ops@example.org"]
    assert [name.rsplit(".", 1)[1] for name, _ in sent["attachments"]] == ["csv"]
    post = mattermost.create_post.await_args.args
    assert post[1] == "c1"
    assert post[2].startswith("Fleet is ready (20")


def test_incomplete_report_is_kept_but_not_delivered(
    factory, held, engine_client, query, mail, mattermost
) -> None:
    query.side_effect = ReportQueryError("unknown field")

    run = _execute(factory, _create(factory, email=EMAIL, mattermost=MATTERMOST))

    assert (run.status, run.emailed, run.posted) == ("failed", False, False)
    assert run.snapshot_id is not None
    assert "unknown field" in run.error
    mail.assert_not_called()
    mattermost.create_post.assert_not_awaited()


def test_failed_email_stops_the_announcement_and_hides_the_server(
    factory, held, engine_client, query, mail, mattermost
) -> None:
    mail.side_effect = MailSendError("smtp.internal:25 refused")

    run = _execute(factory, _create(factory, email=EMAIL, mattermost=MATTERMOST))

    assert (run.status, run.emailed, run.posted) == ("failed", False, False)
    assert "smtp.internal" not in run.error
    mattermost.create_post.assert_not_awaited()


def test_unexpected_error_is_recorded_without_its_text(
    factory, held, engine_client, monkeypatch
) -> None:
    schedule_id = _create(factory)
    monkeypatch.setattr(ReportService, "generate", MagicMock(side_effect=OSError("/srv/secret")))

    run = _execute(factory, schedule_id)

    assert run.status == "failed"
    assert "secret" not in run.error


def test_without_delivery_the_snapshot_is_enough(factory, held, engine_client, query) -> None:
    run = _execute(factory, _create(factory))

    assert (run.status, run.emailed, run.posted) == ("success", False, False)


def test_only_the_newest_executions_are_kept(factory, held, engine_client) -> None:
    schedule_id = _create(factory)
    with factory() as db:
        repository = ReportSchedulesRepository(db)
        ids = [repository.create_run(schedule_id, trigger="manual").id for _ in range(4)]
        for run_id in ids:
            repository.claim_run(run_id, schedule_id, f"e{run_id}")
            repository.finish_run(run_id, status="success")
        repository.prune_runs(schedule_id, keep=2)
        assert [run.id for run in repository.list_runs(schedule_id, 10)] == ids[:1:-1]


# -- run now and cleanup -------------------------------------------------------------------------


def test_run_now_records_an_engine_outage(factory, held, engine_client, monkeypatch) -> None:
    from hatchet.workflows.report_schedule_trigger import workflow
    from services.execution.dispatch_breaker import dispatch_breaker

    schedule_id = _create(factory)
    monkeypatch.setattr(dispatch_breaker, "is_open", lambda: False)
    monkeypatch.setattr(type(workflow), "run", MagicMock(side_effect=RuntimeError("down")))
    monkeypatch.setattr(dispatch_breaker, "record_failure", lambda: None)

    with factory() as db:
        result = ReportScheduleService(db).run_now(schedule_id, OWNER)

    assert result.status == "failed"


def test_deleting_the_report_removes_its_schedules(factory, held, engine_client) -> None:
    _create(factory)

    with factory() as db:
        ReportService(db).delete_definition(1)
        assert ReportSchedulesRepository(db).list_with_report_name() == []
    engine_client.crons.delete.assert_called_once_with("cron-1")


def test_email_recipients_are_cleaned() -> None:
    delivery_config = EmailDelivery(to=["A <a@example.org>", "a@example.org"])

    assert delivery_config.to == ["a@example.org"]


# -- calendar ------------------------------------------------------------------------------------


def test_calendar_shows_planned_and_past_report_runs(factory, held, engine_client, query) -> None:
    from services.dashboard.schedule_calendar import build_schedule_calendar

    schedule_id = _create(factory)
    _execute(factory, schedule_id)
    now = datetime.now(UTC)
    window = (now - timedelta(days=1), now + timedelta(days=8))
    runs, schedules = MagicMock(), MagicMock()
    runs.list_scheduled_runs_between.return_value = []
    schedules.list_enabled_with_workflow.return_value = []
    schedules.names_by_id.return_value = {}

    with factory() as db:
        repository = ReportSchedulesRepository(db)
        shown = build_schedule_calendar(
            runs, schedules, OWNER, *window, now, report_repo=repository
        )
        hidden = build_schedule_calendar(runs, schedules, OWNER, *window, now)

    kinds = {(e.kind, e.target, e.workflow_name) for e in shown.events}
    assert kinds == {("run", "report", "Fleet"), ("planned", "report", "Fleet")}
    assert hidden.events == []


# -- review findings -----------------------------------------------------------------------------


def _runs(factory, schedule_id: int) -> list[ReportScheduleRun]:
    with factory() as db:
        return ReportSchedulesRepository(db).list_runs(schedule_id, 100)


def _deliver(factory, schedule_id: int, run_id: int) -> None:
    asyncio.run(delivery.execute_run(factory, schedule_id=schedule_id, run_id=run_id))


def test_nothing_is_sent_after_the_delivery_window(
    factory, held, engine_client, query, mail, mattermost, monkeypatch
) -> None:
    schedule_id = _create(factory, email=EMAIL, mattermost=MATTERMOST)
    monkeypatch.setattr(delivery, "DELIVERY_WINDOW_SECONDS", -1)

    run = _execute(factory, schedule_id)

    assert run.status == "failed"
    mail.assert_not_called()
    mattermost.create_post.assert_not_awaited()


def test_an_execution_closed_while_generating_is_not_delivered_or_reopened(
    factory, held, engine_client, query, mail
) -> None:
    schedule_id = _create(factory, email=EMAIL)
    run_id = _fire(factory, schedule_id)
    result = query.return_value

    def interrupted(*args):
        with factory() as db:
            ReportSchedulesRepository(db).fail_active_runs("interrupted", run_id=run_id)
        return result

    query.side_effect = interrupted
    _deliver(factory, schedule_id, run_id)

    mail.assert_not_called()
    [run] = _runs(factory, schedule_id)
    assert (run.status, run.error) == ("failed", "interrupted")


@pytest.mark.parametrize("lost", ["mail:send", "reports:send"])
def test_a_permission_lost_while_generating_stops_the_email(
    factory, held, engine_client, query, mail, lost
) -> None:
    schedule_id = _create(factory, email=EMAIL)
    result = query.return_value

    def revoke(*args):
        held.discard(lost)
        return result

    query.side_effect = revoke

    run = _execute(factory, schedule_id)

    assert lost in run.error
    mail.assert_not_called()


def test_disabling_at_fire_removes_the_trigger(factory, held, engine_client) -> None:
    schedule_id = _create(factory)
    held.discard("reports:write")

    assert _fire(factory, schedule_id) is None

    engine_client.crons.delete.assert_called_once_with("cron-1")
    with factory() as db:
        assert db.get(ReportSchedule, schedule_id).hatchet_cron_id is None


def test_a_trigger_that_could_not_be_removed_is_remembered(factory, held, engine_client) -> None:
    schedule_id = _create(factory)
    held.discard("reports:write")
    engine_client.crons.delete.side_effect = RuntimeError("down")

    _fire(factory, schedule_id)

    with factory() as db:
        row = db.get(ReportSchedule, schedule_id)
        assert (row.enabled, row.hatchet_cron_id) == (False, "cron-1")


def test_pruning_keeps_queued_executions(factory, held, engine_client) -> None:
    schedule_id = _create(factory)
    with factory() as db:
        repository = ReportSchedulesRepository(db)
        done = repository.create_run(schedule_id, trigger="manual").id
        repository.claim_run(done, schedule_id, "e-done")
        repository.finish_run(done, status="success")
        queued = [repository.create_run(schedule_id, trigger="manual").id for _ in range(3)]
        repository.prune_runs(schedule_id, keep=1)

    assert sorted(run.id for run in _runs(factory, schedule_id)) == [done, *queued]


def test_an_execution_of_another_schedule_is_not_claimed(factory, held, engine_client) -> None:
    first, second = _create(factory), _create(factory)
    with factory() as db:
        run_id = ReportSchedulesRepository(db).create_run(first, trigger="manual").id

    claimed = prepare_execution(factory, schedule_id=second, execution_id=run_id, engine_run_id="e")

    assert claimed is None
    assert _runs(factory, first)[0].status == "queued"


def test_a_run_now_that_fails_before_its_claim_is_closed(
    factory, held, engine_client, monkeypatch
) -> None:
    from hatchet.workflows import report_schedule_trigger as trigger

    schedule_id = _create(factory)
    with factory() as db:
        run_id = ReportSchedulesRepository(db).create_run(schedule_id, trigger="manual").id
    monkeypatch.setattr("core.database.SessionLocal", factory)
    task = trigger.fail_execution
    function = getattr(task, "_fn", None) or task.fn
    payload = trigger.ReportScheduleTriggerInput(schedule_id=schedule_id, execution_id=run_id)

    asyncio.run(function(payload, MagicMock(workflow_run_id="e9")))

    assert _runs(factory, schedule_id)[0].status == "failed"


def test_mattermost_errors_do_not_store_the_server_text(
    factory, held, engine_client, query, mail, mattermost
) -> None:
    mattermost.create_post.side_effect = MattermostAPIError("redirected to http://inner:8065")

    run = _execute(factory, _create(factory, mattermost=MATTERMOST))

    assert run.status == "failed"
    assert "inner" not in run.error


def test_a_reader_sees_no_recipients_or_failure_text(
    factory, held, engine_client, query, mail
) -> None:
    mail.side_effect = MailSendError("refused")
    schedule_id = _create(factory, email=EMAIL)
    _execute(factory, schedule_id)
    held.discard("reports:write")

    with factory() as db:
        service = ReportScheduleService(db)
        [listed] = service.list_schedules(OTHER)
        [run] = service.list_runs(schedule_id, OTHER)

    assert (listed.email.to, listed.can_manage) == ([], False)
    assert run.error.startswith("Failed.")


def test_the_creator_may_manage_and_sees_the_recipients(factory, held, engine_client, mail) -> None:
    _create(factory, email=EMAIL)

    with factory() as db:
        [listed] = ReportScheduleService(db).list_schedules(OWNER)

    assert (listed.email.to, listed.can_manage) == (["ops@example.org"], True)


def test_creating_needs_the_permission_of_the_report_source(factory, held, engine_client) -> None:
    with factory() as db:
        db.get(ReportDefinition, 1).sections = [
            {"id": "s1", "title": "D", "query": {"source": "nautobot", "dataset": "devices"}}
        ]
        db.commit()

    with pytest.raises(ValidationFailedError, match="sources.nautobot:read"):
        _create(factory)


def test_calendar_without_workflow_permissions_shows_reports_only(
    factory, held, engine_client
) -> None:
    from services.dashboard.schedule_calendar import build_schedule_calendar

    _create(factory)
    now = datetime.now(UTC)
    runs, schedules = MagicMock(), MagicMock()

    with factory() as db:
        calendar = build_schedule_calendar(
            runs,
            schedules,
            OTHER,
            now,
            now + timedelta(days=8),
            now,
            report_repo=ReportSchedulesRepository(db),
            include_workflows=False,
        )

    assert {event.target for event in calendar.events} == {"report"}
    schedules.list_enabled_with_workflow.assert_not_called()
    runs.list_scheduled_runs_between.assert_not_called()


@pytest.mark.parametrize(
    ("granted", "status", "kinds"),
    [
        (set(), 403, None),
        ({"reports:read"}, 200, (True, False)),
        ({"workflows:read", "workflow_runs:read"}, 200, (False, True)),
    ],
)
def test_calendar_route_shows_each_kind_by_its_own_permission(
    monkeypatch, granted, status, kinds
) -> None:
    from fastapi import HTTPException

    from routers import dashboard

    monkeypatch.setattr(
        RBACService, "has_permission", lambda self, uid, res, act: f"{res}:{act}" in granted
    )
    service = MagicMock()
    now = datetime.now(UTC)
    call = lambda: dashboard.get_dashboard_schedule_calendar(  # noqa: E731
        start=now, end=now, current_user=MagicMock(id=1), db=MagicMock(), service=service
    )

    if status == 403:
        with pytest.raises(HTTPException) as error:
            call()
        assert error.value.status_code == 403
        return
    call()
    options = service.schedule_calendar.call_args.kwargs
    assert (options["include_reports"], options["include_workflows"]) == kinds


def test_a_cancelled_task_leaves_its_thread_unable_to_send(
    factory, held, engine_client, query, mail
) -> None:
    schedule_id = _create(factory, email=EMAIL)
    run_id = _fire(factory, schedule_id)
    generating, release = threading.Event(), threading.Event()
    result = query.return_value

    def slow(*args):
        generating.set()
        release.wait(timeout=5)
        return result

    query.side_effect = slow

    async def cancel_while_generating() -> None:
        task = asyncio.create_task(
            delivery.execute_run(factory, schedule_id=schedule_id, run_id=run_id)
        )
        await asyncio.to_thread(generating.wait, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        release.set()

    asyncio.run(cancel_while_generating())  # returns only once the thread has ended

    mail.assert_not_called()

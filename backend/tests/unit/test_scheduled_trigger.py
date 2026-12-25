"""S2-04: a schedule is re-validated against its creator every time it fires."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.models.runs import WorkflowRun, WorkflowStepResult
from core.models.schedules import WorkflowSchedule
from core.models.users import User
from core.models.workflows import Workflow
from hatchet.workflows import scheduled_trigger
from hatchet.workflows.scheduled_trigger import ScheduledTriggerInput
from services.auth.rbac_service import RBACService
from services.auth.step_permission_service import StepPermissionService


@pytest.fixture
def db_factory():
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    User.metadata.create_all(
        engine,
        tables=[
            User.__table__,
            Workflow.__table__,
            WorkflowSchedule.__table__,
            WorkflowRun.__table__,
            WorkflowStepResult.__table__,
        ],
    )
    factory = sessionmaker(bind=engine)
    yield factory
    engine.dispose()


def _fire(factory, schedule_id: int, workflow_id: int):
    fn = getattr(scheduled_trigger.dispatch, "_fn", None) or scheduled_trigger.dispatch.fn
    with patch("core.database.SessionLocal", factory):
        return asyncio.run(
            fn(ScheduledTriggerInput(schedule_id=schedule_id, workflow_id=workflow_id), MagicMock())
        )


def _seed(factory, *, active=True, visibility="public", wf_creator=None, canvas_nodes=None):
    with factory() as db:
        owner = User(username="owner", password_hash="h", is_active=active)
        other = User(username="other", password_hash="h", is_active=True)
        db.add_all([owner, other])
        db.commit()
        wf = Workflow(
            name="w",
            creator_id=other.id if wf_creator is None else wf_creator,
            visibility=visibility,
            canvas_nodes=canvas_nodes or [],
            canvas_edges=[],
        )
        db.add(wf)
        db.commit()
        sch = WorkflowSchedule(
            uuid="s1",
            workflow_id=wf.id,
            created_by_id=owner.id,
            schedule_type="cron",
            cron_expression="0 * * * *",
            enabled=True,
            run_inputs={},
        )
        db.add(sch)
        db.commit()
        return sch.id, wf.id, owner.id


def _enabled(factory, schedule_id: int) -> bool:
    with factory() as db:
        return db.get(WorkflowSchedule, schedule_id).enabled


def test_trigger_skips_disabled_schedule(db_factory, monkeypatch) -> None:
    # A row stored disabled (a schedule whose Hatchet registration failed) can never fire.
    monkeypatch.setattr(RBACService, "has_permission", lambda *a, **k: True)
    sid, wid, _ = _seed(db_factory)
    with db_factory() as db:
        db.get(WorkflowSchedule, sid).enabled = False
        db.commit()
    assert _fire(db_factory, sid, wid) == {"skipped": True}


def test_fire_skips_and_disables_for_inactive_creator(db_factory, monkeypatch) -> None:
    monkeypatch.setattr(RBACService, "has_permission", lambda *a, **k: True)
    sid, wid, _ = _seed(db_factory, active=False)
    result = _fire(db_factory, sid, wid)
    assert result == {"skipped": True, "reason": "creator_not_authorised"}
    assert _enabled(db_factory, sid) is False


def test_fire_skips_for_creator_who_lost_workflows_execute(db_factory, monkeypatch) -> None:
    monkeypatch.setattr(RBACService, "has_permission", lambda *a, **k: False)
    sid, wid, _ = _seed(db_factory)
    assert _fire(db_factory, sid, wid)["reason"] == "creator_not_authorised"
    assert _enabled(db_factory, sid) is False


def test_fire_skips_when_workflow_became_private_and_creator_is_not_owner(
    db_factory, monkeypatch
) -> None:
    monkeypatch.setattr(RBACService, "has_permission", lambda *a, **k: True)
    sid, wid, _ = _seed(db_factory, visibility="private")
    assert _fire(db_factory, sid, wid)["reason"] == "creator_not_authorised"
    assert _enabled(db_factory, sid) is False


SSH_STEP = {"id": "n1", "data": {"kind": "run-command", "pluginConfig": {}}}


def _creator_holds(monkeypatch, *permissions: str) -> None:
    monkeypatch.setattr(
        StepPermissionService, "held_permissions", lambda self, user_id: frozenset(permissions)
    )


def test_fire_disables_the_schedule_when_the_creator_lost_a_step_permission(
    db_factory, monkeypatch
) -> None:
    monkeypatch.setattr(RBACService, "has_permission", lambda *a, **k: True)
    _creator_holds(monkeypatch)  # still holds workflows:execute, lost netmiko:execute
    sid, wid, _ = _seed(db_factory, canvas_nodes=[SSH_STEP])
    with patch("services.execution.schedule_fire.start_scheduled_run") as start:
        result = _fire(db_factory, sid, wid)
    assert result["skipped"] is True
    assert result["reason"] == "creator_missing_permissions"
    assert _enabled(db_factory, sid) is False
    start.assert_not_called()
    with db_factory() as db:
        assert db.query(WorkflowRun).count() == 0


def test_a_skipped_fire_does_not_mark_the_schedule_as_triggered(db_factory, monkeypatch) -> None:
    monkeypatch.setattr(RBACService, "has_permission", lambda *a, **k: True)
    _creator_holds(monkeypatch)
    sid, wid, _ = _seed(db_factory, canvas_nodes=[SSH_STEP])
    with patch("services.execution.schedule_fire.start_scheduled_run"):
        _fire(db_factory, sid, wid)
    with db_factory() as db:
        assert db.get(WorkflowSchedule, sid).last_triggered_at is None


def test_fire_runs_the_workflow_when_the_creator_still_holds_what_it_needs(
    db_factory, monkeypatch
) -> None:
    monkeypatch.setattr(RBACService, "has_permission", lambda *a, **k: True)
    _creator_holds(monkeypatch, "netmiko:execute")
    sid, wid, owner_id = _seed(db_factory, canvas_nodes=[SSH_STEP])
    with patch("services.execution.schedule_fire.start_scheduled_run") as start:
        start.return_value = MagicMock(id=42, status="running")
        result = _fire(db_factory, sid, wid)
    assert result == {"run_id": 42}
    assert start.call_args.kwargs["acting_user_id"] == owner_id


def test_fire_checks_the_permissions_of_the_creator_not_of_the_workflow_owner(
    db_factory, monkeypatch
) -> None:
    seen: list[int | None] = []

    def held(self, user_id):
        seen.append(user_id)
        return frozenset()

    monkeypatch.setattr(RBACService, "has_permission", lambda *a, **k: True)
    monkeypatch.setattr(StepPermissionService, "held_permissions", held)
    sid, wid, owner_id = _seed(db_factory, canvas_nodes=[SSH_STEP])
    with patch("services.execution.schedule_fire.start_scheduled_run"):
        _fire(db_factory, sid, wid)
    assert seen == [owner_id]


PUSH_STEP = {
    "id": "n1",
    "data": {"kind": "git-push", "pluginConfig": {"git_repository_id": 5}},
}


def test_fire_disables_the_schedule_when_the_creator_may_not_push_to_the_repository(
    db_factory, monkeypatch
) -> None:
    """Not an admin, and the workflow pushes to a sensitive repository: nothing will ever start."""
    monkeypatch.setattr(RBACService, "has_permission", lambda *a, **k: True)
    _creator_holds(monkeypatch, "git.operations:execute", "git.files:write")
    asked: list[int | None] = []

    def denial(self, user_id, plugin, config):
        asked.append(user_id)
        return "Step 'Git Push': needs the administrator role"

    monkeypatch.setattr(StepPermissionService, "git_write_denial", denial)
    sid, wid, owner_id = _seed(db_factory, canvas_nodes=[PUSH_STEP])
    with patch("services.execution.schedule_fire.start_scheduled_run") as start:
        result = _fire(db_factory, sid, wid)
    assert asked == [owner_id]  # the creator, who fires it, is the one held to the rule
    assert result == {"skipped": True, "reason": "creator_missing_permissions"}
    assert _enabled(db_factory, sid) is False
    start.assert_not_called()
    with db_factory() as db:
        assert db.query(WorkflowRun).count() == 0
        assert db.get(WorkflowSchedule, sid).last_triggered_at is None


def test_fire_runs_when_the_creator_may_push_to_the_repository(db_factory, monkeypatch) -> None:
    monkeypatch.setattr(RBACService, "has_permission", lambda *a, **k: True)
    _creator_holds(monkeypatch, "git.operations:execute", "git.files:write")
    monkeypatch.setattr(
        StepPermissionService, "git_write_denial", lambda self, user_id, plugin, config: None
    )
    sid, wid, _ = _seed(db_factory, canvas_nodes=[PUSH_STEP])
    with patch("services.execution.schedule_fire.start_scheduled_run") as start:
        start.return_value = MagicMock(id=7, status="running")
        result = _fire(db_factory, sid, wid)
    assert result == {"run_id": 7}


def test_dispatch_failure_marks_run_failed(db_factory, monkeypatch) -> None:
    monkeypatch.setattr(RBACService, "has_permission", lambda *a, **k: True)
    sid, wid, _ = _seed(db_factory)
    boom = MagicMock()
    boom.run.side_effect = RuntimeError("hatchet down password=hunter2")
    with patch("hatchet.workflows.dispatch.resolve_dispatch_workflow", return_value=boom):
        result = _fire(db_factory, sid, wid)
    assert result["status"] == "failed"
    with db_factory() as db:
        run = db.get(WorkflowRun, result["run_id"])
        assert run.status == "failed"
        assert run.error_id
        assert "hunter2" not in (run.error_message or "")


def test_fired_run_records_the_schedule_that_started_it(db_factory, monkeypatch) -> None:
    # The schedule calendar attributes past runs to their schedule through this link.
    monkeypatch.setattr(RBACService, "has_permission", lambda *a, **k: True)
    sid, wid, _ = _seed(db_factory)
    boom = MagicMock()
    boom.run.side_effect = RuntimeError("engine down")
    with patch("hatchet.workflows.dispatch.resolve_dispatch_workflow", return_value=boom):
        result = _fire(db_factory, sid, wid)
    with db_factory() as db:
        assert db.get(WorkflowRun, result["run_id"]).schedule_id == sid


def _start(factory, sid: int, wid: int, uid: int, **kwargs):
    from services.execution.schedule_fire import start_scheduled_run

    with factory() as db:
        schedule = db.get(WorkflowSchedule, sid)
        workflow = db.get(Workflow, wid)
        run = start_scheduled_run(
            db,
            schedule,
            workflow,
            acting_user_id=uid,
            plugin_registry_service=MagicMock(),
            **kwargs,
        )
        return run.id, run.status, run.error_message


def test_open_breaker_fails_run_now_fast_without_calling_hatchet(db_factory) -> None:
    from services.execution.dispatch_breaker import dispatch_breaker

    sid, wid, uid = _seed(db_factory)
    engine = MagicMock()
    dispatch_breaker.record_failure()
    try:
        with (
            patch("hatchet.workflows.dispatch.resolve_dispatch_workflow", return_value=engine),
            patch("services.execution.schedule_fire.WorkflowValidationService") as validation,
        ):
            validation.return_value.validate.return_value.has_errors = False
            _, status, message = _start(db_factory, sid, wid, uid, use_dispatch_breaker=True)
    finally:
        dispatch_breaker.reset()
    assert status == "failed"
    assert message == "Workflow execution engine unavailable"
    engine.run.assert_not_called()


def test_worker_path_ignores_the_breaker(db_factory) -> None:
    from services.execution.dispatch_breaker import dispatch_breaker

    sid, wid, uid = _seed(db_factory)
    engine = MagicMock()
    engine.run.return_value.workflow_run_id = "hr-1"
    dispatch_breaker.record_failure()
    try:
        with (
            patch("hatchet.workflows.dispatch.resolve_dispatch_workflow", return_value=engine),
            patch("services.execution.schedule_fire.WorkflowValidationService") as validation,
        ):
            validation.return_value.validate.return_value.has_errors = False
            _, status, _ = _start(db_factory, sid, wid, uid)
    finally:
        dispatch_breaker.reset()
    assert status != "failed"
    engine.run.assert_called_once()


def test_collision_is_an_already_started_run_not_a_failure(db_factory) -> None:
    from hatchet_sdk import IdempotencyCollisionError

    from services.execution.dispatch_breaker import dispatch_breaker

    sid, wid, uid = _seed(db_factory)
    engine = MagicMock()
    engine.run.side_effect = IdempotencyCollisionError("engine-run-9")
    try:
        with (
            patch("hatchet.workflows.dispatch.resolve_dispatch_workflow", return_value=engine),
            patch("services.execution.schedule_fire.WorkflowValidationService") as validation,
        ):
            validation.return_value.validate.return_value.has_errors = False
            run_id, status, _ = _start(db_factory, sid, wid, uid, use_dispatch_breaker=True)
        assert not dispatch_breaker.is_open()
    finally:
        dispatch_breaker.reset()
    assert status != "failed"
    with db_factory() as db:
        assert db.get(WorkflowRun, run_id).hatchet_run_id == "engine-run-9"


def _register_cron(factory, schedule_id: int) -> None:
    with factory() as db:
        db.get(WorkflowSchedule, schedule_id).hatchet_cron_id = "cron-1"
        db.commit()


def _cron_id(factory, schedule_id: int) -> str | None:
    with factory() as db:
        return db.get(WorkflowSchedule, schedule_id).hatchet_cron_id


@pytest.fixture
def engine_client(monkeypatch) -> MagicMock:
    client = MagicMock()
    monkeypatch.setattr(scheduled_trigger, "hatchet", client)
    return client


@pytest.mark.parametrize(
    ("may_execute", "canvas_nodes"), [(False, []), (True, [SSH_STEP])], ids=["creator", "step"]
)
def test_disabling_at_fire_removes_the_cron(
    db_factory, monkeypatch, engine_client, may_execute, canvas_nodes
) -> None:
    # A left-over cron would fire a second time once the schedule is enabled again.
    monkeypatch.setattr(RBACService, "has_permission", lambda *a, **k: may_execute)
    monkeypatch.setattr(StepPermissionService, "missing_for_canvas", lambda *a, **k: ["x"])
    monkeypatch.setattr(
        "services.auth.step_permission_service.describe_missing", lambda *a, **k: "x"
    )
    sid, wid, _ = _seed(db_factory, canvas_nodes=canvas_nodes)
    _register_cron(db_factory, sid)

    _fire(db_factory, sid, wid)

    engine_client.crons.delete.assert_called_once_with("cron-1")
    assert (_enabled(db_factory, sid), _cron_id(db_factory, sid)) == (False, None)


def test_a_cron_that_could_not_be_removed_is_remembered(
    db_factory, monkeypatch, engine_client
) -> None:
    monkeypatch.setattr(RBACService, "has_permission", lambda *a, **k: False)
    engine_client.crons.delete.side_effect = RuntimeError("down")
    sid, wid, _ = _seed(db_factory)
    _register_cron(db_factory, sid)

    _fire(db_factory, sid, wid)

    # The next edit of the schedule removes it.
    assert (_enabled(db_factory, sid), _cron_id(db_factory, sid)) == (False, "cron-1")

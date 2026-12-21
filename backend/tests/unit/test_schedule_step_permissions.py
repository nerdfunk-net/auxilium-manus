"""ENFORCE_RBAC phase 3: a schedule can only be active for a creator who may run its steps.

A schedule fires as its creator, so creating or editing an *active* one is refused when the creator
lacks a permission a step of the workflow needs. A disabled schedule cannot fire and may always
be saved, and switching one off is never blocked.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.orm import Session

from core.domain_exceptions import ValidationFailedError
from core.models.git import GitRepository
from models.schedules import WorkflowScheduleCreate, WorkflowScheduleUpdate
from repositories.plugin_repository import PluginRepository
from services.execution.schedule_service import ScheduleService
from services.git.repository_service import GitRepositoryService
from services.plugin_registry.plugin_registry_service import PluginRegistryService
from tests.unit._rbac_helpers import add_user, grant_role, override, rbac_session
from tests.unit.test_schedule_service import _schedule_row, _workflow

REGISTRY = Path(__file__).resolve().parents[2] / "workflow_steps" / "registry.yaml"
SSH_STEP = {"id": "n1", "data": {"kind": "run-command", "pluginConfig": {}}}


@pytest.fixture(scope="module")
def plugins() -> PluginRegistryService:
    return PluginRegistryService(PluginRepository(REGISTRY))


@pytest.fixture
def db() -> Iterator[Session]:
    with rbac_session() as session:
        yield session


@pytest.fixture(autouse=True)
def engine() -> Iterator[MagicMock]:
    with (
        patch("services.execution.schedule_service.hatchet") as hatchet,
        patch("services.execution.schedule_service.BackgroundTierService"),
    ):
        hatchet.crons.create.return_value = MagicMock(id="cron-xyz")
        yield hatchet


def _service(db: Session, nodes: list[dict[str, Any]]) -> ScheduleService:
    service = ScheduleService(db)
    service.repo = MagicMock()
    service.wf_repo = MagicMock()
    service.tier_repo = MagicMock()
    service.tier_repo.get_by_workflow_id.return_value = MagicMock(concurrency_limit=1)
    workflow = _workflow()
    workflow.canvas_nodes = nodes
    service.wf_repo.get_by_id.return_value = (workflow, None)
    service.repo.create.return_value = _schedule_row()
    return service


def _create(enabled: bool = True) -> WorkflowScheduleCreate:
    return WorkflowScheduleCreate(
        workflow_id=10,
        name="Site A",
        schedule_type="cron",
        cron_expression="0 8 * * *",
        enabled=enabled,
        run_inputs={},
        concurrency_limit=1,
    )


def _viewer(db: Session):
    user = add_user(db, "viewer")
    grant_role(db, user, "viewer")
    return user


def test_an_active_schedule_is_refused_when_the_creator_lacks_a_step_permission(
    db: Session, plugins: PluginRegistryService, engine: MagicMock
) -> None:
    user = _viewer(db)
    service = _service(db, [SSH_STEP])
    with pytest.raises(ValidationFailedError) as caught:
        service.create_schedule(_create(), user.id, plugin_registry_service=plugins)
    assert "Run Command" in caught.value.detail
    assert "netmiko:execute" in caught.value.detail
    service.repo.create.assert_not_called()
    engine.crons.create.assert_not_called()


def test_a_disabled_schedule_can_always_be_saved(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _viewer(db)
    service = _service(db, [SSH_STEP])
    service.create_schedule(_create(enabled=False), user.id, plugin_registry_service=plugins)
    service.repo.create.assert_called_once()


def test_a_creator_who_holds_the_permission_may_schedule(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _viewer(db)
    override(db, user, "netmiko", "execute", granted=True)
    service = _service(db, [SSH_STEP])
    service.create_schedule(_create(), user.id, plugin_registry_service=plugins)
    service.repo.create.assert_called_once()


def test_a_workflow_of_steps_that_need_nothing_is_never_refused(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _viewer(db)
    node = {"id": "n1", "data": {"kind": "log-message", "pluginConfig": {}}}
    service = _service(db, [node])
    service.create_schedule(_create(), user.id, plugin_registry_service=plugins)
    service.repo.create.assert_called_once()


def _updating(db: Session, creator_id: int, *, enabled: bool) -> ScheduleService:
    service = _service(db, [SSH_STEP])
    service.repo.get_by_id.return_value = _schedule_row(created_by_id=creator_id, enabled=enabled)
    service.repo.update.side_effect = lambda row, **fields: row
    return service


def test_enabling_a_schedule_the_creator_cannot_run_is_refused(
    db: Session, plugins: PluginRegistryService
) -> None:
    creator = _viewer(db)
    service = _updating(db, creator.id, enabled=False)
    with pytest.raises(ValidationFailedError):
        service.update_schedule(
            3, WorkflowScheduleUpdate(enabled=True), creator.id, plugin_registry_service=plugins
        )
    service.repo.update.assert_not_called()


def test_editing_an_active_schedule_the_creator_cannot_run_is_refused(
    db: Session, plugins: PluginRegistryService
) -> None:
    creator = _viewer(db)
    service = _updating(db, creator.id, enabled=True)
    with pytest.raises(ValidationFailedError):
        service.update_schedule(
            3, WorkflowScheduleUpdate(name="renamed"), creator.id, plugin_registry_service=plugins
        )


def test_switching_a_schedule_off_is_never_blocked(
    db: Session, plugins: PluginRegistryService
) -> None:
    creator = _viewer(db)
    service = _updating(db, creator.id, enabled=True)
    service.update_schedule(
        3, WorkflowScheduleUpdate(enabled=False), creator.id, plugin_registry_service=plugins
    )
    service.repo.update.assert_called_once()


def test_editing_a_disabled_schedule_is_not_blocked(
    db: Session, plugins: PluginRegistryService
) -> None:
    creator = _viewer(db)
    service = _updating(db, creator.id, enabled=False)
    service.update_schedule(
        3, WorkflowScheduleUpdate(name="renamed"), creator.id, plugin_registry_service=plugins
    )
    service.repo.update.assert_called_once()


def test_an_admin_editing_it_is_checked_against_the_creator_not_the_admin(
    db: Session, plugins: PluginRegistryService
) -> None:
    creator = _viewer(db)
    admin = add_user(db, "root")
    grant_role(db, admin, "admin")
    service = _updating(db, creator.id, enabled=False)
    with pytest.raises(ValidationFailedError):
        service.update_schedule(
            3, WorkflowScheduleUpdate(enabled=True), admin.id, plugin_registry_service=plugins
        )


# ------------------------------------------------- pushing to a sensitive repository's branch


@pytest.fixture
def gdb() -> Iterator[Session]:
    with rbac_session(GitRepository) as session:
        yield session


def _push_node(db: Session, category: str) -> dict[str, Any]:
    repo_id = GitRepositoryService(db).create_repository(
        {"name": f"r-{category}", "category": category, "url": "https://example.com/x.git"}
    )
    return {"id": "p", "data": {"kind": "git-push", "pluginConfig": {"git_repository_id": repo_id}}}


def _git_writer(db: Session):
    user = _viewer(db)
    override(db, user, "git.files", "write", granted=True)
    override(db, user, "git.operations", "execute", granted=True)
    return user


def test_an_active_schedule_that_pushes_to_a_sensitive_repository_is_refused_for_a_non_admin(
    gdb: Session, plugins: PluginRegistryService, engine: MagicMock
) -> None:
    user = _git_writer(gdb)
    service = _service(gdb, [_push_node(gdb, "templates")])
    with pytest.raises(ValidationFailedError) as caught:
        service.create_schedule(_create(), user.id, plugin_registry_service=plugins)
    assert "templates" in caught.value.detail
    service.repo.create.assert_not_called()
    engine.crons.create.assert_not_called()


def test_the_same_schedule_is_fine_for_an_admin_a_disabled_one_and_an_ordinary_repository(
    gdb: Session, plugins: PluginRegistryService
) -> None:
    admin = add_user(gdb, "root")
    grant_role(gdb, admin, "admin")
    writer = _git_writer(gdb)
    sensitive = _push_node(gdb, "templates")
    _service(gdb, [sensitive]).create_schedule(_create(), admin.id, plugin_registry_service=plugins)
    _service(gdb, [sensitive]).create_schedule(
        _create(enabled=False), writer.id, plugin_registry_service=plugins
    )
    _service(gdb, [_push_node(gdb, "device_configs")]).create_schedule(
        _create(), writer.id, plugin_registry_service=plugins
    )


def test_enabling_such_a_schedule_is_refused_for_its_creator(
    gdb: Session, plugins: PluginRegistryService
) -> None:
    creator = _git_writer(gdb)
    service = _service(gdb, [_push_node(gdb, "cicd_pipeline")])
    service.repo.get_by_id.return_value = _schedule_row(created_by_id=creator.id, enabled=False)
    service.repo.update.side_effect = lambda row, **fields: row
    with pytest.raises(ValidationFailedError):
        service.update_schedule(
            3, WorkflowScheduleUpdate(enabled=True), creator.id, plugin_registry_service=plugins
        )


def _run_now_service(db: Session, user_id: int, *, enabled: bool = True) -> ScheduleService:
    service = _service(db, [SSH_STEP])
    service.repo.get_by_id.return_value = _schedule_row(created_by_id=user_id, enabled=enabled)
    return service


def test_run_now_disables_an_active_schedule_whose_creator_lost_a_step_permission(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _viewer(db)
    service = _run_now_service(db, user.id)
    with patch("services.execution.schedule_service.start_scheduled_run") as start:
        with pytest.raises(ValidationFailedError) as caught:
            service.run_now(3, user.id, plugin_registry_service=plugins)
    assert "netmiko:execute" in str(caught.value)
    assert "disabled" in str(caught.value)
    start.assert_not_called()
    service.repo.update.assert_called_once()
    assert service.repo.update.call_args.kwargs == {"enabled": False}


def test_run_now_still_starts_when_the_creator_holds_the_permissions(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = add_user(db, "operator")
    grant_role(db, user, "viewer")
    override(db, user, "netmiko", "execute", granted=True)
    service = _run_now_service(db, user.id)
    run = MagicMock(id=5, status="pending", error_message=None)
    with patch("services.execution.schedule_service.start_scheduled_run", return_value=run):
        result = service.run_now(3, user.id, plugin_registry_service=plugins)
    assert result.run_id == 5
    service.repo.update.assert_not_called()


def test_run_now_of_a_disabled_schedule_is_left_to_the_run_gate(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _viewer(db)
    service = _run_now_service(db, user.id, enabled=False)
    failed = MagicMock(id=6, status="failed", error_message="Blocked by pre-run validation")
    with patch("services.execution.schedule_service.start_scheduled_run", return_value=failed):
        result = service.run_now(3, user.id, plugin_registry_service=plugins)
    assert result.status == "failed"
    service.repo.update.assert_not_called()


def test_run_now_disables_an_active_schedule_that_has_no_creator(
    db: Session, plugins: PluginRegistryService
) -> None:
    admin = add_user(db, "root")
    grant_role(db, admin, "admin")
    service = _service(db, [SSH_STEP])
    service.repo.get_by_id.return_value = _schedule_row(created_by_id=None, enabled=True)
    with patch("services.execution.schedule_service.start_scheduled_run") as start:
        with pytest.raises(ValidationFailedError):
            service.run_now(3, admin.id, plugin_registry_service=plugins)
    start.assert_not_called()
    assert service.repo.update.call_args.kwargs == {"enabled": False}

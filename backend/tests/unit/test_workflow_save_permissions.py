"""ENFORCE_RBAC phase 5: saving a workflow cannot add or change a step the saver may not run.

A user could otherwise build a workflow around steps they lack the permission for and hand it to
someone else, or schedule it from a role they later get back. The check looks at what the save
*introduces*: nodes that are new, or whose step kind or configuration changed. Steps left as they
were, moved on the canvas, relabelled or removed are not the saver's doing, so a user without a
permission can still edit the rest of a workflow that already contains such a step.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock, create_autospec, patch

import pytest
from sqlalchemy.orm import Session

from core.domain_exceptions import AccessDeniedError, ValidationFailedError
from core.models.git import GitRepository
from models.workflows import WorkflowCreate, WorkflowUpdate
from repositories.plugin_repository import PluginRepository
from services.auth.step_permission_service import MissingPermission, StepPermissionService
from services.git.repository_service import GitRepositoryService
from services.plugin_registry.plugin_registry_service import PluginRegistryService
from services.workflow.ai_write_gate import AiWriteGate
from services.workflow.workflow_service import WorkflowService
from tests.unit._rbac_helpers import add_user, grant_role, override, rbac_session

REGISTRY = Path(__file__).resolve().parents[2] / "workflow_steps" / "registry.yaml"


@pytest.fixture(scope="module")
def plugins() -> PluginRegistryService:
    return PluginRegistryService(PluginRepository(REGISTRY))


@pytest.fixture
def db() -> Iterator[Session]:
    with rbac_session() as session:
        yield session


def _node(node_id: str, kind: str, config: dict[str, Any] | None = None, **data: Any):
    node_data: dict[str, Any] = {"kind": kind, **data}
    if config is not None:
        node_data["pluginConfig"] = config
    return {"id": node_id, "type": "workflowNode", "position": {"x": 0, "y": 0}, "data": node_data}


SSH = _node("n1", "run-command", {"commands": ["show version"]})
LOG = _node("n2", "log-message", {"message": "hi"})


def _viewer(db: Session):
    user = add_user(db, "viewer")
    grant_role(db, user, "viewer")
    return user


def _operator(db: Session):
    user = _viewer(db)
    override(db, user, "netmiko", "execute", granted=True)
    return user


# --------------------------------------------------------------- what a save introduces


def _missing(db: Session, plugins: PluginRegistryService, user_id, old, new):
    by_id = {plugin.id: plugin for plugin in plugins.get_registry().plugins}
    return StepPermissionService(db, by_id).missing_for_changed(user_id, old, new)


def test_a_new_step_is_checked(db: Session, plugins: PluginRegistryService) -> None:
    user = _viewer(db)
    assert _missing(db, plugins, user.id, [LOG], [LOG, SSH]) == [
        MissingPermission("n1", "run-command", "netmiko:execute")
    ]


def test_a_step_left_as_it_was_is_not_checked(db: Session, plugins: PluginRegistryService) -> None:
    user = _viewer(db)
    assert _missing(db, plugins, user.id, [SSH, LOG], [SSH, LOG]) == []


def test_moving_or_relabelling_a_step_is_not_a_change(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _viewer(db)
    moved = {**SSH, "position": {"x": 400, "y": 90}, "data": {**SSH["data"], "label": "Renamed"}}
    assert _missing(db, plugins, user.id, [SSH], [moved]) == []


def test_changing_what_a_step_does_is_checked(db: Session, plugins: PluginRegistryService) -> None:
    user = _viewer(db)
    edited = _node("n1", "run-command", {"commands": ["show running-config"]})
    assert [m.permission for m in _missing(db, plugins, user.id, [SSH], [edited])] == [
        "netmiko:execute"
    ]


def test_turning_one_step_into_another_is_checked(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _viewer(db)
    swapped = _node("n2", "send-webhook", {})  # the node that was a log step now sends a webhook
    assert [m.permission for m in _missing(db, plugins, user.id, [LOG], [swapped])] == [
        "webhooks:send"
    ]


def test_changing_only_the_kind_of_a_step_is_checked(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _viewer(db)
    old, new = [_node("n", "log-message", {})], [_node("n", "send-webhook", {})]
    assert [m.permission for m in _missing(db, plugins, user.id, old, new)] == ["webhooks:send"]


def test_a_node_without_an_id_cannot_hide_a_step(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _viewer(db)
    anonymous = {"data": {"kind": "run-command", "pluginConfig": {}}}
    assert [m.permission for m in _missing(db, plugins, user.id, [anonymous], [anonymous])] == [
        "netmiko:execute"
    ]


def test_removing_a_step_is_never_checked(db: Session, plugins: PluginRegistryService) -> None:
    user = _viewer(db)
    assert _missing(db, plugins, user.id, [SSH, LOG], [LOG]) == []


def test_a_missing_plugin_config_equals_an_empty_one(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _viewer(db)
    bare, empty = _node("n1", "run-command"), _node("n1", "run-command", {})
    assert _missing(db, plugins, user.id, [bare], [empty]) == []


def test_the_configuration_decides_what_the_changed_step_needs(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _viewer(db)  # holds git.files:read, not export_files:read
    old = [_node("r", "read-from-file", {"source": "git"})]
    new = [_node("r", "read-from-file", {"source": "filesystem"})]
    assert [m.permission for m in _missing(db, plugins, user.id, old, new)] == ["export_files:read"]


def test_a_holder_may_add_and_change_it(db: Session, plugins: PluginRegistryService) -> None:
    user = _operator(db)
    assert _missing(db, plugins, user.id, [LOG], [LOG, SSH]) == []


def test_nothing_changed_never_reads_the_permissions(
    db: Session, plugins: PluginRegistryService
) -> None:
    from services.auth.rbac_service import RBACService

    user = _viewer(db)
    with patch.object(RBACService, "get_user_permission_strings") as read:
        _missing(db, plugins, user.id, [SSH], [SSH])
    read.assert_not_called()


# ------------------------------------------------------------------- the service saves


def _service(db: Session, plugins: PluginRegistryService, existing: list[dict] | None = None):
    service = WorkflowService(db, plugin_registry_service=plugins)
    service.repo = MagicMock()
    service.git = MagicMock()
    service.changes = MagicMock()
    service.ai_gate = create_autospec(AiWriteGate, instance=True)
    workflow = MagicMock(
        id=5,
        creator_id=0,
        canvas_nodes=existing if existing is not None else [],
        canvas_edges=[],
        canvas_groups=[],
        static_attributes=[],
        ai_released=False,
    )
    service.repo.get_by_id.return_value = (workflow, "owner")
    service.repo.update.return_value = workflow
    service.repo.create.return_value = workflow
    service._may_manage = MagicMock(return_value=True)  # type: ignore[method-assign]
    return service


@pytest.fixture(autouse=True)
def _response() -> Iterator[None]:
    with patch("services.workflow.workflow_service._to_response"):
        yield


def _repo_of(service: WorkflowService) -> MagicMock:
    return cast(MagicMock, service.repo)


def _create(nodes: list[dict]) -> WorkflowCreate:
    return WorkflowCreate(name="w", canvas_nodes=nodes, canvas_edges=[])


def _update(**fields: Any) -> WorkflowUpdate:
    return WorkflowUpdate.model_validate(fields)


def test_creating_a_workflow_with_a_step_the_creator_cannot_run_is_refused(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _viewer(db)
    service = _service(db, plugins)
    with pytest.raises(ValidationFailedError) as caught:
        service.create_workflow(_create([SSH]), user.id)
    assert "Run Command" in caught.value.detail
    assert "netmiko:execute" in caught.value.detail
    _repo_of(service).create.assert_not_called()


def test_creating_it_as_a_holder_works(db: Session, plugins: PluginRegistryService) -> None:
    user = _operator(db)
    service = _service(db, plugins)
    service.create_workflow(_create([SSH, LOG]), user.id)
    _repo_of(service).create.assert_called_once()


def test_creating_a_workflow_of_steps_that_need_nothing_works(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _viewer(db)
    service = _service(db, plugins)
    service.create_workflow(_create([LOG]), user.id)
    _repo_of(service).create.assert_called_once()


def test_adding_a_step_in_an_update_is_refused(db: Session, plugins: PluginRegistryService) -> None:
    user = _viewer(db)
    service = _service(db, plugins, existing=[LOG])
    with pytest.raises(ValidationFailedError) as caught:
        service.update_workflow(5, _update(canvas_nodes=[LOG, SSH]), user.id)
    assert "netmiko:execute" in caught.value.detail
    _repo_of(service).update.assert_not_called()


def test_editing_the_rest_of_a_workflow_that_already_has_the_step_is_allowed(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _viewer(db)
    service = _service(db, plugins, existing=[SSH, LOG])
    moved = {**SSH, "position": {"x": 9, "y": 9}}
    service.update_workflow(5, _update(canvas_nodes=[moved, LOG]), user.id)
    _repo_of(service).update.assert_called_once()


def test_an_update_without_a_canvas_is_not_checked(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _viewer(db)
    service = _service(db, plugins, existing=[SSH])
    service.update_workflow(5, _update(description="new text"), user.id)
    _repo_of(service).update.assert_called_once()


def test_removing_the_step_is_allowed(db: Session, plugins: PluginRegistryService) -> None:
    user = _viewer(db)
    service = _service(db, plugins, existing=[SSH, LOG])
    service.update_workflow(5, _update(canvas_nodes=[LOG]), user.id)
    _repo_of(service).update.assert_called_once()


def test_a_holder_may_change_the_step(db: Session, plugins: PluginRegistryService) -> None:
    user = _operator(db)
    service = _service(db, plugins, existing=[SSH])
    edited = _node("n1", "run-command", {"commands": ["show clock"]})
    service.update_workflow(5, _update(canvas_nodes=[edited]), user.id)
    _repo_of(service).update.assert_called_once()


def test_restoring_an_old_version_is_checked_like_any_update(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _viewer(db)
    service = _service(db, plugins, existing=[LOG])
    service.repo.get_by_id.return_value[0].is_version_controlled = True
    service.git.restore_version.return_value = _update(canvas_nodes=[LOG, SSH])
    with pytest.raises((ValidationFailedError, AccessDeniedError)):
        service.restore_workflow_version(5, "abc1234", user.id)
    _repo_of(service).update.assert_not_called()


# ----------------------------------------------------------------- the AI-assisted path


def _ai_service(db: Session, plugins: PluginRegistryService, enabled_by_id: int | None):
    service = _service(db, plugins, existing=[LOG])
    service.ai_gate.assert_may_write.return_value = MagicMock(enabled_by_id=enabled_by_id)
    return service


def test_an_ai_edit_is_checked_for_the_human_who_enabled_the_session(
    db: Session, plugins: PluginRegistryService
) -> None:
    ai = add_user(db, "ai-assistant")  # holds nothing the step needs
    human = _operator(db)
    service = _ai_service(db, plugins, enabled_by_id=human.id)
    service.update_workflow_for_ai_session(
        5, _update(canvas_nodes=[LOG, SSH]), ai_user_id=ai.id, actor_username="ai-assistant"
    )
    _repo_of(service).update.assert_called_once()


def test_an_ai_edit_the_human_could_not_run_is_refused(
    db: Session, plugins: PluginRegistryService
) -> None:
    ai = add_user(db, "ai-assistant")
    human = _viewer(db)
    service = _ai_service(db, plugins, enabled_by_id=human.id)
    with pytest.raises(ValidationFailedError) as caught:
        service.update_workflow_for_ai_session(
            5, _update(canvas_nodes=[LOG, SSH]), ai_user_id=ai.id, actor_username="ai-assistant"
        )
    assert "netmiko:execute" in caught.value.detail
    _repo_of(service).update.assert_not_called()


def test_an_ai_edit_is_not_checked_for_the_ai_account_itself(
    db: Session, plugins: PluginRegistryService
) -> None:
    """The AI account never holds step permissions; checking it would forbid every device step."""
    ai = add_user(db, "ai-assistant")
    human = _operator(db)
    service = _ai_service(db, plugins, enabled_by_id=human.id)
    with patch.object(StepPermissionService, "missing_for_changed", return_value=[]) as check:
        service.update_workflow_for_ai_session(
            5, _update(canvas_nodes=[LOG, SSH]), ai_user_id=ai.id, actor_username="ai-assistant"
        )
    assert check.call_args.args[0] == human.id


def test_an_ai_session_whose_human_is_gone_may_not_add_a_guarded_step(
    db: Session, plugins: PluginRegistryService
) -> None:
    ai = add_user(db, "ai-assistant")
    service = _ai_service(db, plugins, enabled_by_id=None)
    with pytest.raises(ValidationFailedError):
        service.update_workflow_for_ai_session(
            5, _update(canvas_nodes=[LOG, SSH]), ai_user_id=ai.id, actor_username="ai-assistant"
        )
    _repo_of(service).update.assert_not_called()


def test_an_ai_session_whose_human_is_gone_may_still_edit_steps_that_need_nothing(
    db: Session, plugins: PluginRegistryService
) -> None:
    ai = add_user(db, "ai-assistant")
    service = _ai_service(db, plugins, enabled_by_id=None)
    other = _node("n3", "log-message", {"message": "more"})
    service.update_workflow_for_ai_session(
        5, _update(canvas_nodes=[LOG, other]), ai_user_id=ai.id, actor_username="ai-assistant"
    )
    _repo_of(service).update.assert_called_once()


# ------------------------------------------------- pushing to a sensitive repository's branch


@pytest.fixture
def gdb() -> Iterator[Session]:
    with rbac_session(GitRepository) as session:
        yield session


def _repo(db: Session, category: str) -> int:
    return GitRepositoryService(db).create_repository(
        {"name": f"r-{category}", "category": category, "url": "https://example.com/x.git"}
    )


def _push(repo_id: int, node_id: str = "p") -> dict[str, Any]:
    return _node(node_id, "git-push", {"git_repository_id": repo_id})


def _git_writer(db: Session):
    user = _viewer(db)
    override(db, user, "git.files", "write", granted=True)
    override(db, user, "git.operations", "execute", granted=True)
    return user


def test_a_save_may_not_add_a_push_to_a_sensitive_repository_for_a_non_admin(
    gdb: Session, plugins: PluginRegistryService
) -> None:
    user = _git_writer(gdb)
    service = _service(gdb, plugins, existing=[LOG])
    with pytest.raises(ValidationFailedError) as caught:
        service.update_workflow(
            5, _update(canvas_nodes=[LOG, _push(_repo(gdb, "templates"))]), user.id
        )
    assert "templates" in caught.value.detail
    _repo_of(service).update.assert_not_called()


def test_creating_a_workflow_that_pushes_to_a_sensitive_repository_is_refused_too(
    gdb: Session, plugins: PluginRegistryService
) -> None:
    user = _git_writer(gdb)
    service = _service(gdb, plugins)
    with pytest.raises(ValidationFailedError):
        service.create_workflow(_create([_push(_repo(gdb, "workflows"))]), user.id)
    _repo_of(service).create.assert_not_called()


def test_an_admin_and_an_ordinary_repository_are_fine(
    gdb: Session, plugins: PluginRegistryService
) -> None:
    admin = add_user(gdb, "root")
    grant_role(gdb, admin, "admin")
    writer = _git_writer(gdb)
    sensitive, ordinary = _repo(gdb, "templates"), _repo(gdb, "device_configs")
    _service(gdb, plugins).create_workflow(_create([_push(sensitive)]), admin.id)
    _service(gdb, plugins).create_workflow(_create([_push(ordinary)]), writer.id)


def test_a_step_left_as_it_was_is_not_checked_again(
    gdb: Session, plugins: PluginRegistryService
) -> None:
    user = _git_writer(gdb)
    step = _push(_repo(gdb, "templates"))
    service = _service(gdb, plugins, existing=[step, LOG])
    moved = {**step, "position": {"x": 5, "y": 5}}
    service.update_workflow(5, _update(canvas_nodes=[moved, LOG]), user.id)
    _repo_of(service).update.assert_called_once()


def test_pointing_an_existing_push_at_a_sensitive_repository_is_checked(
    gdb: Session, plugins: PluginRegistryService
) -> None:
    user = _git_writer(gdb)
    service = _service(gdb, plugins, existing=[_push(_repo(gdb, "device_configs"))])
    with pytest.raises(ValidationFailedError):
        service.update_workflow(5, _update(canvas_nodes=[_push(_repo(gdb, "templates"))]), user.id)

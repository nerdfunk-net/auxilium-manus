"""ENFORCE_RBAC phase 3: the pre-run validation reports the permissions the acting user lacks.

``WorkflowValidationService.validate`` runs before every manual, scheduled, AI, child and
change-request run (``RunService._assert_no_blocking_validation_errors``,
``schedule_fire.start_scheduled_run``) and behind the editor's "Validate" button, so one finding
(``missing_step_permission``, an error) blocks all of them and shows up on the node that needs it.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from sqlalchemy.orm import Session

from models.workflow_validation import ValidationFinding
from repositories.plugin_repository import PluginRepository
from services.plugin_registry.plugin_registry_service import PluginRegistryService
from services.workflow.workflow_validation_service import WorkflowValidationService
from tests.unit._rbac_helpers import add_user, grant_role, override, rbac_session

CODE = "missing_step_permission"
REGISTRY = Path(__file__).resolve().parents[2] / "workflow_steps" / "registry.yaml"


@pytest.fixture(scope="module")
def plugins() -> PluginRegistryService:
    return PluginRegistryService(PluginRepository(REGISTRY))


@pytest.fixture
def db() -> Iterator[Session]:
    with rbac_session() as session:
        yield session


def _node(node_id: str, kind: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"id": node_id, "data": {"kind": kind, "pluginConfig": config or {}}}


def _validate(
    db: Any, plugins: PluginRegistryService, nodes: list[dict[str, Any]], user_id: int | None
) -> list[ValidationFinding]:
    service = WorkflowValidationService(db, plugins)
    service._settings_repo = MagicMock()
    return service.validate(nodes, [], acting_user_id=user_id).findings


def _permission_findings(findings: list[ValidationFinding]) -> list[ValidationFinding]:
    return [finding for finding in findings if finding.code == CODE]


def test_a_user_without_the_permission_gets_an_error_on_the_node(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = add_user(db, "viewer")
    grant_role(db, user, "viewer")
    findings = _permission_findings(_validate(db, plugins, [_node("n1", "run-command")], user.id))
    assert len(findings) == 1
    finding = findings[0]
    assert (finding.node_id, finding.tier, finding.severity) == ("n1", 2, "error")
    assert "netmiko:execute" in finding.message
    assert "Run Command" in finding.message


def test_the_finding_blocks_the_run(db: Session, plugins: PluginRegistryService) -> None:
    user = add_user(db, "viewer")
    grant_role(db, user, "viewer")
    service = WorkflowValidationService(db, plugins)
    service._settings_repo = MagicMock()
    assert service.validate([_node("n1", "run-command")], [], acting_user_id=user.id).has_errors


def test_a_user_who_holds_it_gets_no_finding(db: Session, plugins: PluginRegistryService) -> None:
    user = add_user(db, "op")
    grant_role(db, user, "viewer")
    override(db, user, "netmiko", "execute", granted=True)
    assert _permission_findings(_validate(db, plugins, [_node("n1", "run-command")], user.id)) == []


def test_an_admin_holds_everything(db: Session, plugins: PluginRegistryService) -> None:
    admin = add_user(db, "root")
    grant_role(db, admin, "admin")
    nodes = [_node("n1", "run-command"), _node("n2", "configure-replace-config")]
    assert _permission_findings(_validate(db, plugins, nodes, admin.id)) == []


def test_every_missing_permission_of_a_step_is_reported(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = add_user(db, "viewer")
    grant_role(db, user, "viewer")
    findings = _permission_findings(
        _validate(db, plugins, [_node("n1", "configure-replace-config")], user.id)
    )
    text = " ".join(finding.message for finding in findings)
    assert len(findings) == 3
    for permission in ("sources.pyats:read", "sources.pyats:execute", "devices.config:replace"):
        assert permission in text


def test_each_node_is_reported_on_its_own(db: Session, plugins: PluginRegistryService) -> None:
    user = add_user(db, "viewer")
    grant_role(db, user, "viewer")
    nodes = [_node("a", "run-command"), _node("b", "send-webhook"), _node("c", "log-message")]
    findings = _permission_findings(_validate(db, plugins, nodes, user.id))
    assert sorted(finding.node_id or "" for finding in findings) == ["a", "b"]


def test_what_a_step_needs_can_depend_on_its_configuration(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = add_user(db, "viewer")
    grant_role(db, user, "viewer")  # holds git.files:read, not export_files:read
    git = _validate(db, plugins, [_node("n", "read-from-file", {"source": "git"})], user.id)
    export = _validate(
        db, plugins, [_node("n", "read-from-file", {"source": "filesystem"})], user.id
    )
    assert _permission_findings(git) == []
    assert [f.message for f in _permission_findings(export)] != []
    assert "export_files:read" in _permission_findings(export)[0].message


def test_an_inactive_user_lacks_everything(db: Session, plugins: PluginRegistryService) -> None:
    gone = add_user(db, "gone", active=False)
    grant_role(db, gone, "admin")
    assert len(_permission_findings(_validate(db, plugins, [_node("n", "run-command")], gone.id)))


def test_a_decoration_and_an_unknown_kind_are_not_permission_findings(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = add_user(db, "viewer")
    grant_role(db, user, "viewer")
    nodes = [_node("l", "label"), _node("u", "no-such-step")]
    assert _permission_findings(_validate(db, plugins, nodes, user.id)) == []


def test_without_an_acting_user_every_guarded_step_is_reported(
    db: Session, plugins: PluginRegistryService
) -> None:
    """Nobody holds the permission, so a run for no user fails closed."""
    findings = _validate(db, plugins, [_node("n", "run-command"), _node("p", "log-message")], None)
    assert [f.node_id for f in _permission_findings(findings)] == ["n"]


def test_a_canvas_of_steps_that_need_nothing_never_reads_the_permissions(
    plugins: PluginRegistryService,
) -> None:
    db = MagicMock()
    findings = _validate(db, plugins, [_node("n", "log-message")], 7)
    assert _permission_findings(findings) == []
    db.execute.assert_not_called()
    db.get.assert_not_called()


_OMITTED = object()


def _validate_for(
    db: Any,
    plugins: PluginRegistryService,
    nodes: list[dict[str, Any]],
    *,
    acting: int,
    permissions: Any = _OMITTED,
) -> list[ValidationFinding]:
    service = WorkflowValidationService(db, plugins)
    service._settings_repo = MagicMock()
    extra = {} if permissions is _OMITTED else {"permissions_user_id": permissions}
    return service.validate(nodes, [], acting_user_id=acting, **extra).findings


def test_permissions_can_be_checked_for_someone_other_than_the_acting_user(
    db: Session, plugins: PluginRegistryService
) -> None:
    """AI-assisted edits: references resolve for the ai-assistant account, but the steps it writes
    are on behalf of the human who enabled the session, so their permissions are the ones that
    count."""
    ai = add_user(db, "ai-assistant")
    human = add_user(db, "human")
    grant_role(db, human, "viewer")
    override(db, human, "netmiko", "execute", granted=True)
    nodes = [_node("n1", "run-command")]
    assert (
        _permission_findings(_validate_for(db, plugins, nodes, acting=ai.id, permissions=human.id))
        == []
    )


def test_the_named_user_is_the_one_who_is_missing_the_permission(
    db: Session, plugins: PluginRegistryService
) -> None:
    holder = add_user(db, "holder")
    grant_role(db, holder, "admin")
    human = add_user(db, "human")
    grant_role(db, human, "viewer")
    nodes = [_node("n1", "run-command")]
    findings = _validate_for(db, plugins, nodes, acting=holder.id, permissions=human.id)
    assert len(_permission_findings(findings)) == 1


def test_without_a_named_user_the_acting_user_is_checked(
    db: Session, plugins: PluginRegistryService
) -> None:
    viewer = add_user(db, "viewer")
    grant_role(db, viewer, "viewer")
    findings = _validate_for(db, plugins, [_node("n1", "run-command")], acting=viewer.id)
    assert len(_permission_findings(findings)) == 1


def test_an_explicit_none_means_nobody_not_the_acting_user(
    db: Session, plugins: PluginRegistryService
) -> None:
    """An AI session whose human is gone passes ``None``: the ai-assistant account, which is the
    acting user, must not stand in for them."""
    holder = add_user(db, "holder")
    grant_role(db, holder, "admin")  # would pass if the acting user were used
    findings = _validate_for(
        db, plugins, [_node("n1", "run-command")], acting=holder.id, permissions=None
    )
    assert len(_permission_findings(findings)) == 1

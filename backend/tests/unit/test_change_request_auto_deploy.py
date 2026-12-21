"""ENFORCE_RBAC phase 6: a webhook auto-deploy runs as the user who staged the change request.

The signed webhook has no logged-in user, so the deploy used to run as nobody and nothing could be
checked. It now runs as the user whose run staged the change request (``source_run_id`` →
``triggered_by_id``): that user must still be active, still hold ``workflows:execute`` and still
hold what the deploy workflow's steps need, or the deploy is refused and the change request stays
staged with the reason, ready for a person to approve.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import Table, create_engine
from sqlalchemy.orm import Session, sessionmaker

from core.domain_exceptions import AccessDeniedError
from core.models.background_tier import WorkflowBackgroundTier
from core.models.change_requests import ChangeRequest
from core.models.git import GitRepository
from core.models.rbac import Permission, Role, RolePermission, UserPermission, UserRole
from core.models.runs import WorkflowRun, WorkflowStepResult
from core.models.users import User
from core.models.workflows import Workflow
from repositories.run_repository import RunRepository
from services.auth.rbac_seed import seed_rbac
from services.change_requests.change_request_service import ChangeRequestService
from services.git.repository_service import GitRepositoryService
from tests.unit._rbac_helpers import add_user, grant_role, override

TABLES = (
    User,
    Workflow,
    WorkflowRun,
    WorkflowStepResult,
    WorkflowBackgroundTier,
    ChangeRequest,
    Role,
    Permission,
    RolePermission,
    UserRole,
    UserPermission,
    GitRepository,
)
SSH_STEP = {"id": "n1", "data": {"kind": "run-command", "pluginConfig": {}}}


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    Workflow.metadata.create_all(engine, tables=[cast(Table, m.__table__) for m in TABLES])
    session = sessionmaker(bind=engine)()
    seed_rbac(session)
    yield session
    session.close()
    engine.dispose()


@pytest.fixture(autouse=True)
def engine_run() -> Iterator[MagicMock]:
    with patch("hatchet.workflows.workflow_run.workflow.run") as run:
        run.return_value = MagicMock(workflow_run_id="hatchet-1")
        yield run


def _operator(db: Session, name: str = "stager"):
    """A user who may run workflows and SSH steps."""
    user = add_user(db, name)
    grant_role(db, user, "viewer")
    override(db, user, "workflows", "execute", granted=True)
    override(db, user, "netmiko", "execute", granted=True)
    return user


def _deploy_workflow(db: Session, creator_id: int, nodes: list | None = None, **fields: Any):
    workflow = Workflow(
        uuid=fields.pop("uuid", "wf-deploy"),
        name="Deploy",
        creator_id=creator_id,
        visibility=fields.pop("visibility", "public"),
        canvas_nodes=nodes or [],
        canvas_edges=[],
    )
    db.add(workflow)
    db.commit()
    return workflow


def _staged(db: Session, deploy: Workflow, staged_by: int | None) -> ChangeRequest:
    source_run_id = None
    if staged_by is not None:
        run = RunRepository(db).create_run(
            workflow_id=deploy.id,
            triggered_by_id=staged_by,
            trigger_type="manual",
            device_ids=[],
        )
        source_run_id = run.id
    return ChangeRequestService(db).create_from_step(
        source_workflow_id=None,
        source_run_id=source_run_id,
        deploy_workflow_id=deploy.id,
        git_repository_id=3,
        base_branch="main",
        branch="manus/cr-1",
        commit_sha="abc123",
        title="t",
        device_ids=["d1"],
        run_inputs={},
        diff_artifact_id="a1",
        diff_stats={},
        expires_after_hours=168,
    )


# ------------------------------------------------------------------- who staged it


def test_the_staging_user_is_the_user_of_the_run_that_opened_the_request(db: Session) -> None:
    user = _operator(db)
    request = _staged(db, _deploy_workflow(db, user.id), user.id)
    assert ChangeRequestService(db).staging_user_id(request) == user.id


def test_a_request_without_a_source_run_has_no_staging_user(db: Session) -> None:
    user = _operator(db)
    request = _staged(db, _deploy_workflow(db, user.id), None)
    assert ChangeRequestService(db).staging_user_id(request) is None


def test_a_deleted_source_run_leaves_no_staging_user(db: Session) -> None:
    user = _operator(db)
    request = _staged(db, _deploy_workflow(db, user.id), user.id)
    run = RunRepository(db).get_run_by_id(cast(int, request.source_run_id))
    assert run is not None
    db.delete(run[0])
    db.commit()
    assert ChangeRequestService(db).staging_user_id(request) is None


def test_a_source_run_whose_user_is_gone_leaves_no_staging_user(db: Session) -> None:
    user = _operator(db)
    request = _staged(db, _deploy_workflow(db, user.id), user.id)
    run = RunRepository(db).get_run_by_id(cast(int, request.source_run_id))
    assert run is not None
    run[0].triggered_by_id = None  # the user was deleted
    db.commit()
    assert ChangeRequestService(db).staging_user_id(request) is None


# ----------------------------------------------------------------- the deploy runs as them


def test_an_auto_deploy_runs_as_the_user_who_staged_the_request(db: Session) -> None:
    user = _operator(db)
    request = _staged(db, _deploy_workflow(db, user.id), user.id)
    response = ChangeRequestService(db).auto_deploy(request.id)
    assert response.status == "deploying"
    run = RunRepository(db).get_run_by_id(cast(int, response.deploy_run_id))
    assert run is not None
    assert run[0].triggered_by_id == user.id
    assert run[0].trigger_type == "webhook"


def test_the_staging_user_is_not_recorded_as_the_approver(db: Session) -> None:
    """The review happened on the git host; nobody in the app approved it."""
    user = _operator(db)
    request = _staged(db, _deploy_workflow(db, user.id), user.id)
    ChangeRequestService(db).auto_deploy(request.id)
    db.refresh(request)
    assert request.approved_by_id is None
    assert request.approved_via == "webhook"


def test_a_click_in_the_app_still_runs_as_the_approver(db: Session) -> None:
    stager = _operator(db, "stager")
    approver = _operator(db, "approver")
    request = _staged(db, _deploy_workflow(db, stager.id), stager.id)
    response = ChangeRequestService(db).approve(request.id, actor_user_id=approver.id, via="ui")
    run = RunRepository(db).get_run_by_id(cast(int, response.deploy_run_id))
    assert run is not None
    assert run[0].triggered_by_id == approver.id
    db.refresh(request)
    assert request.approved_by_id == approver.id


def test_nothing_deploys_as_nobody(db: Session, engine_run: MagicMock) -> None:
    user = _operator(db)
    request = _staged(db, _deploy_workflow(db, user.id), user.id)
    with pytest.raises(AccessDeniedError):
        ChangeRequestService(db).approve(request.id, actor_user_id=None, via="webhook")
    engine_run.assert_not_called()
    db.refresh(request)
    assert request.status == "staged"


def test_a_reviewed_request_is_not_deployed_as_nobody_either(
    db: Session, engine_run: MagicMock
) -> None:
    user = _operator(db)
    request = _staged(db, _deploy_workflow(db, user.id), user.id)
    ChangeRequestService(db).mark_reviewed(request.id, via="webhook")
    with pytest.raises(AccessDeniedError):
        ChangeRequestService(db).deploy(request.id, actor_user_id=None)
    engine_run.assert_not_called()
    db.refresh(request)
    assert request.status == "approved"


# ------------------------------------------------------------------------- refusals


def _refused(db: Session, request: ChangeRequest, engine_run: MagicMock) -> str:
    with pytest.raises(AccessDeniedError) as caught:
        ChangeRequestService(db).auto_deploy(request.id)
    engine_run.assert_not_called()
    db.refresh(request)
    assert request.status == "staged"
    assert request.approved_via is None
    return caught.value.detail


def test_a_request_with_no_staging_user_is_not_auto_deployed(
    db: Session, engine_run: MagicMock
) -> None:
    user = _operator(db)
    request = _staged(db, _deploy_workflow(db, user.id), None)
    assert "no user" in _refused(db, request, engine_run)


def test_a_staging_user_who_is_no_longer_active_is_refused(
    db: Session, engine_run: MagicMock
) -> None:
    user = _operator(db)
    request = _staged(db, _deploy_workflow(db, user.id), user.id)
    user.is_active = False
    db.commit()
    assert "no longer" in _refused(db, request, engine_run)


def test_a_staging_user_who_lost_workflows_execute_is_refused(
    db: Session, engine_run: MagicMock
) -> None:
    user = _operator(db)
    request = _staged(db, _deploy_workflow(db, user.id), user.id)
    override(db, user, "workflows", "execute", granted=False)
    assert "workflows" in _refused(db, request, engine_run).lower()


def test_a_deploy_step_the_staging_user_may_not_run_is_refused_by_name(
    db: Session, engine_run: MagicMock
) -> None:
    user = _operator(db)
    request = _staged(db, _deploy_workflow(db, user.id, [SSH_STEP]), user.id)
    override(db, user, "netmiko", "execute", granted=False)
    message = _refused(db, request, engine_run)
    assert "Run Command" in message
    assert "netmiko:execute" in message


def test_a_private_deploy_workflow_of_someone_else_is_refused(
    db: Session, engine_run: MagicMock
) -> None:
    owner = _operator(db, "owner")
    stager = _operator(db, "stager")
    deploy = _deploy_workflow(db, owner.id, visibility="private")
    request = _staged(db, deploy, stager.id)
    _refused(db, request, engine_run)


def _push_step(repo_id: int) -> dict:
    return {
        "id": "n1",
        "data": {"kind": "git-push", "pluginConfig": {"git_repository_id": repo_id}},
    }


def _git_repo(db: Session, category: str) -> int:
    return GitRepositoryService(db).create_repository(
        {"name": f"r-{category}", "category": category, "url": "https://example.com/x.git"}
    )


def _git_operator(db: Session, name: str = "stager"):
    user = _operator(db, name)
    override(db, user, "git.files", "write", granted=True)
    override(db, user, "git.operations", "execute", granted=True)
    return user


def test_a_deploy_that_pushes_to_a_sensitive_repository_is_refused_for_a_non_admin(
    db: Session, engine_run: MagicMock
) -> None:
    """The refusal is the same AccessDeniedError as a missing permission, before anything moves."""
    user = _git_operator(db)
    deploy = _deploy_workflow(db, user.id, [_push_step(_git_repo(db, "templates"))])
    request = _staged(db, deploy, user.id)
    message = _refused(db, request, engine_run)
    assert "templates" in message
    assert "Git Push" in message


def test_the_same_deploy_is_allowed_for_an_admin_stager(db: Session) -> None:
    admin = add_user(db, "boss")
    grant_role(db, admin, "admin")
    deploy = _deploy_workflow(db, admin.id, [_push_step(_git_repo(db, "templates"))])
    request = _staged(db, deploy, admin.id)
    # The preflight passes; the run itself may still fail validation for unrelated reasons
    # (a lone push step has no upstream devices), which is not what this test is about.
    ChangeRequestService(db)._assert_principal_may_deploy(admin.id, deploy)
    assert request.status == "staged"


def test_a_deploy_that_pushes_to_an_ordinary_repository_passes_the_preflight(db: Session) -> None:
    user = _git_operator(db)
    deploy = _deploy_workflow(db, user.id, [_push_step(_git_repo(db, "device_configs"))])
    ChangeRequestService(db)._assert_principal_may_deploy(user.id, deploy)


# ------------------------------------------------------------ recording the refusal


def test_a_refusal_is_recorded_on_the_request_which_stays_staged(db: Session) -> None:
    user = _operator(db)
    request = _staged(db, _deploy_workflow(db, user.id), user.id)
    ChangeRequestService(db).note_auto_deploy_refused(request.id, "no longer allowed")
    db.refresh(request)
    assert request.status == "staged"
    assert request.deploy_error is not None
    assert "no longer allowed" in request.deploy_error


def test_a_refusal_never_touches_a_request_that_moved_on(db: Session) -> None:
    user = _operator(db)
    request = _staged(db, _deploy_workflow(db, user.id), user.id)
    ChangeRequestService(db).reject(request.id, actor_user_id=user.id, reason="no")
    ChangeRequestService(db).note_auto_deploy_refused(request.id, "late")
    db.refresh(request)
    assert request.status == "rejected"
    assert request.deploy_error is None

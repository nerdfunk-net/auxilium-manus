"""ENFORCE_RBAC phase 7 (decision): the steps that push to a repository's configured branch.

The Git Files editor keeps a direct edit of a *sensitive* repository (``templates``, ``agent``,
``workflow_steps``, ``workflows``, ``cicd_pipeline``) with an administrator. ``git-push``,
``store-artifact`` (git destination) and ``backup-aci-config`` write to the same branch with the
same repository credential, so a registry entry names the repository such a step writes to
(``writes_git_repository``) and the same rule is applied for the user the run acts for: when a run
starts, when a schedule fires, and just before the step executes. ``open-change-request`` is outside
it on purpose: it pushes a per-change branch that is reviewed before anything merges.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
import yaml
from pydantic import ValidationError
from sqlalchemy import Table, create_engine
from sqlalchemy.orm import Session, sessionmaker

from core.models.git import GitRepository
from core.models.rbac import Permission, Role, RolePermission, UserPermission, UserRole
from core.models.users import User
from models.plugins import PluginDefinition, PluginGitWrite
from repositories.plugin_repository import PluginRepository
from services.auth.rbac_seed import seed_rbac
from services.auth.step_permission_service import StepPermissionService, git_write_repository_id
from services.execution.step_runner import StepRunner
from services.execution.step_runner.signals import StepPermissionDenied
from services.git.repository_service import GitRepositoryService
from services.plugin_registry.plugin_registry_service import PluginRegistryService
from services.workflow.workflow_validation_service import WorkflowValidationService
from tests.unit._rbac_helpers import add_user, grant_role, override

REGISTRY = Path(__file__).resolve().parents[2] / "workflow_steps" / "registry.yaml"
TABLES = (User, Role, Permission, RolePermission, UserRole, UserPermission, GitRepository)


def _plugin(**fields: Any) -> PluginDefinition:
    return PluginDefinition(
        id="writer",
        name="Writer",
        overview="o",
        description="d",
        artifact_type="t",
        directory="writer",
        **fields,
    )


@pytest.fixture(scope="module")
def plugins() -> PluginRegistryService:
    return PluginRegistryService(PluginRepository(REGISTRY))


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    User.metadata.create_all(engine, tables=[cast(Table, m.__table__) for m in TABLES])
    session = sessionmaker(bind=engine)()
    seed_rbac(session)
    yield session
    session.close()
    engine.dispose()


def _repo(db: Session, category: str, name: str | None = None) -> int:
    return GitRepositoryService(db).create_repository(
        {
            "name": name or f"repo-{category}",
            "category": category,
            "url": "https://example.com/x.git",
        }
    )


def _writer(db: Session, name: str = "writer"):
    """May run git steps, is not an administrator."""
    user = add_user(db, name)
    grant_role(db, user, "viewer")
    for resource, action in (
        ("git.files", "write"),
        ("git.operations", "execute"),
        ("export_files", "write"),
    ):
        override(db, user, resource, action, granted=True)
    return user


def _admin(db: Session):
    user = add_user(db, "root")
    grant_role(db, user, "admin")
    return user


# ------------------------------------------------------------------------ the declaration


def test_a_step_that_does_not_write_a_repository_names_none() -> None:
    assert git_write_repository_id(_plugin(), {"git_repository_id": 3}) is None


def test_a_step_that_always_writes_names_its_repository() -> None:
    plugin = _plugin(writes_git_repository={"repository_key": "git_repository_id"})
    assert git_write_repository_id(plugin, {"git_repository_id": 7}) == 7


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (7, 7),
        ("7", 7),
        (" 7 ", 7),
        (7.0, 7),
        (None, None),
        ("", None),
        (True, None),  # the step refuses these too, so it never reaches a repository
        (7.5, None),
        ("seven", None),
        ([7], None),
    ],
)
def test_the_repository_id_is_read_the_way_the_steps_read_it(raw: Any, expected: Any) -> None:
    plugin = _plugin(writes_git_repository={"repository_key": "git_repository_id"})
    assert git_write_repository_id(plugin, {"git_repository_id": raw}) == expected


def test_the_repository_key_is_configurable() -> None:
    plugin = _plugin(writes_git_repository={"repository_key": "repo"})
    assert git_write_repository_id(plugin, {"repo": 4, "git_repository_id": 9}) == 4


def test_a_condition_decides_whether_the_step_writes() -> None:
    plugin = _plugin(
        writes_git_repository={
            "repository_key": "git_repository_id",
            "when": {"config_key": "destination", "equals": "git", "default": "filesystem"},
        }
    )
    assert git_write_repository_id(plugin, {"destination": "git", "git_repository_id": 2}) == 2
    assert (
        git_write_repository_id(plugin, {"destination": "filesystem", "git_repository_id": 2})
        is None
    )
    assert git_write_repository_id(plugin, {"git_repository_id": 2}) is None  # the default


def test_the_declaration_forbids_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        PluginGitWrite(repository_key="git_repository_id", whenever=True)  # type: ignore[call-arg]


def test_a_condition_needs_exactly_one_test() -> None:
    with pytest.raises(ValidationError):
        PluginGitWrite(repository_key="r", when={"config_key": "destination"})  # type: ignore[arg-type]


# --------------------------------------------------------------------------- the decision


def _writes(**when: Any) -> PluginDefinition:
    return _plugin(
        writes_git_repository={
            "repository_key": "git_repository_id",
            **({"when": when} if when else {}),
        }
    )


@pytest.mark.parametrize(
    "category", ["templates", "agent", "workflow_steps", "workflows", "cicd_pipeline"]
)
def test_a_non_admin_may_not_write_a_sensitive_repository_from_a_step(
    db: Session, category: str
) -> None:
    user = _writer(db)
    repo_id = _repo(db, category)
    denial = StepPermissionService(db).git_write_denial(
        user.id, _writes(), {"git_repository_id": repo_id}
    )
    assert denial is not None
    assert "Writer" in denial
    assert category in denial


def test_an_admin_may(db: Session) -> None:
    repo_id = _repo(db, "templates")
    admin = _admin(db)
    assert (
        StepPermissionService(db).git_write_denial(
            admin.id, _writes(), {"git_repository_id": repo_id}
        )
        is None
    )


@pytest.mark.parametrize(
    "category", ["device_configs", "csv_exports", "batfish", "cockpit_configs"]
)
def test_any_user_may_write_an_ordinary_repository(db: Session, category: str) -> None:
    user = _writer(db)
    repo_id = _repo(db, category)
    assert (
        StepPermissionService(db).git_write_denial(
            user.id, _writes(), {"git_repository_id": repo_id}
        )
        is None
    )


def test_nobody_may_write_a_sensitive_repository(db: Session) -> None:
    repo_id = _repo(db, "templates")
    assert StepPermissionService(db).git_write_denial(
        None, _writes(), {"git_repository_id": repo_id}
    )


def test_a_missing_repository_is_left_to_the_step_to_report(db: Session) -> None:
    user = _writer(db)
    assert (
        StepPermissionService(db).git_write_denial(user.id, _writes(), {"git_repository_id": 999})
        is None
    )


def test_a_step_that_does_not_write_never_looks_at_the_repositories(db: Session) -> None:
    user = _writer(db)
    with patch.object(GitRepositoryService, "get_repository") as lookup:
        service = StepPermissionService(db)
        assert service.git_write_denial(user.id, _plugin(), {"git_repository_id": 1}) is None
        assert (
            service.git_write_denial(user.id, _writes(equals="git", config_key="d"), {"d": "x"})
            is None
        )
    lookup.assert_not_called()


def test_the_per_step_denial_covers_a_writing_step_that_needs_no_permission(db: Session) -> None:
    """The rule does not depend on the step also declaring permissions."""
    user = _writer(db)
    repo_id = _repo(db, "templates")
    service = StepPermissionService(db)
    denial = service.denial_for_step(user.id, _writes(), {"git_repository_id": repo_id})
    assert denial is not None and "templates" in denial
    assert service.denial_for_step(_admin(db).id, _writes(), {"git_repository_id": repo_id}) is None


# ------------------------------------------------------------------- the registry entries

GIT_WRITERS = {
    "git-push": None,
    "store-artifact": ("destination", "git"),
    "backup-aci-config": None,
}


def _registry_plugin(plugin_id: str) -> dict[str, Any]:
    plugins = yaml.safe_load(REGISTRY.read_text())["plugins"]
    return next(p for p in plugins if p["id"] == plugin_id)


def test_exactly_the_steps_that_push_to_the_configured_branch_declare_it() -> None:
    declared = {
        p["id"]
        for p in yaml.safe_load(REGISTRY.read_text())["plugins"]
        if p.get("writes_git_repository")
    }
    assert declared == set(GIT_WRITERS)


@pytest.mark.parametrize(("step_id", "condition"), sorted(GIT_WRITERS.items()))
def test_each_declaration_names_the_real_repository_key_and_condition(
    step_id: str, condition: tuple[str, str] | None
) -> None:
    import importlib

    entry = _registry_plugin(step_id)
    declaration = entry["writes_git_repository"]
    config = importlib.import_module(f"workflow_steps.{entry['directory']}.config").get_config()
    assert declaration["repository_key"] in config
    when = declaration.get("when")
    if condition is None:
        assert when is None
    else:
        assert (when["config_key"], when["equals"]) == condition
        assert when["config_key"] in config
        assert when["default"] == config[when["config_key"]]


def test_a_change_request_step_is_not_one_of_them() -> None:
    assert not _registry_plugin("open-change-request").get("writes_git_repository")


# ------------------------------------------------------------------------ a whole canvas


def _canvas(*nodes: tuple[str, str, dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"id": node_id, "data": {"kind": kind, "pluginConfig": config}}
        for node_id, kind, config in nodes
    ]


def _denials(db: Session, plugins: PluginRegistryService, user_id: int | None, nodes: list):
    by_id = {plugin.id: plugin for plugin in plugins.get_registry().plugins}
    return StepPermissionService(db, by_id).git_write_denials_for_canvas(user_id, nodes)


def test_a_canvas_reports_each_step_the_user_may_not_push(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _writer(db)
    sensitive, ordinary = _repo(db, "templates"), _repo(db, "device_configs")
    nodes = _canvas(
        ("a", "git-push", {"git_repository_id": sensitive}),
        ("b", "git-push", {"git_repository_id": ordinary}),
        ("c", "backup-aci-config", {"git_repository_id": sensitive}),
    )
    denials = _denials(db, plugins, user.id, nodes)
    assert len(denials) == 2
    assert all("templates" in denial for denial in denials)


def test_a_canvas_is_clean_for_an_admin_or_when_nothing_is_pushed(
    db: Session, plugins: PluginRegistryService
) -> None:
    sensitive = _repo(db, "templates")
    nodes = _canvas(
        ("a", "git-push", {"git_repository_id": sensitive}),
        ("b", "store-artifact", {"destination": "filesystem", "git_repository_id": sensitive}),
        ("c", "log-message", {}),
    )
    assert _denials(db, plugins, _admin(db).id, nodes) == []
    assert len(_denials(db, plugins, _writer(db).id, nodes)) == 1  # only the git-push


def test_a_canvas_skips_decorations_unknown_kinds_and_malformed_nodes(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _writer(db)
    sensitive = _repo(db, "templates")
    nodes: list[Any] = _canvas(
        ("l", "label", {"git_repository_id": sensitive}),
        ("u", "no-such-step", {"git_repository_id": sensitive}),
    ) + [{"id": "x"}, {"id": "y", "data": "text"}, {"id": "z", "data": {"kind": 3}}]
    assert _denials(db, plugins, user.id, nodes) == []


def test_a_canvas_that_pushes_nothing_never_reads_the_repositories(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _writer(db)
    with patch.object(GitRepositoryService, "get_repository") as lookup:
        _denials(db, plugins, user.id, _canvas(("n", "log-message", {})))
    lookup.assert_not_called()


# ---------------------------------------------------------------------- before the step runs


def _runner(db: Session, plugins: PluginRegistryService) -> StepRunner:
    runner = StepRunner.__new__(StepRunner)
    runner.db = db
    runner.repo = MagicMock()
    runner.plugin_registry = plugins
    runner._db_lock = asyncio.Lock()
    return runner


async def _check(runner: StepRunner, step: str, user_id: int, config: dict[str, Any]) -> None:
    plugin = runner.plugin_registry.get_plugin(step)
    assert plugin is not None
    run = SimpleNamespace(id=1, uuid="u", triggered_by_id=user_id)
    await runner._assert_may_execute(plugin=plugin, config=config, run=run)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_git_push_to_a_sensitive_repository_is_denied_for_a_writer(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _writer(db)
    repo_id = _repo(db, "templates")
    with pytest.raises(StepPermissionDenied) as caught:
        await _check(_runner(db, plugins), "git-push", user.id, {"git_repository_id": repo_id})
    assert "templates" in str(caught.value)


@pytest.mark.asyncio
async def test_git_push_to_a_sensitive_repository_is_allowed_for_an_admin(
    db: Session, plugins: PluginRegistryService
) -> None:
    admin = _admin(db)
    repo_id = _repo(db, "templates")
    await _check(_runner(db, plugins), "git-push", admin.id, {"git_repository_id": repo_id})


@pytest.mark.asyncio
async def test_git_push_to_an_ordinary_repository_is_allowed_for_a_writer(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _writer(db)
    repo_id = _repo(db, "device_configs")
    await _check(_runner(db, plugins), "git-push", user.id, {"git_repository_id": repo_id})


@pytest.mark.asyncio
async def test_store_artifact_is_checked_only_for_a_git_destination(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _writer(db)
    repo_id = _repo(db, "templates")
    runner = _runner(db, plugins)
    await _check(
        runner,
        "store-artifact",
        user.id,
        {"destination": "filesystem", "git_repository_id": repo_id},
    )
    with pytest.raises(StepPermissionDenied):
        await _check(
            runner, "store-artifact", user.id, {"destination": "git", "git_repository_id": repo_id}
        )


@pytest.mark.asyncio
async def test_backup_aci_config_to_a_sensitive_repository_is_denied(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _writer(db)
    override(db, user, "sources.aci", "read", granted=True)
    repo_id = _repo(db, "cicd_pipeline")
    with pytest.raises(StepPermissionDenied):
        await _check(
            _runner(db, plugins), "backup-aci-config", user.id, {"git_repository_id": repo_id}
        )


@pytest.mark.asyncio
async def test_open_change_request_may_push_a_branch_to_a_sensitive_repository(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _writer(db)
    override(db, user, "change_requests", "create", granted=True)
    repo_id = _repo(db, "cicd_pipeline")
    await _check(
        _runner(db, plugins), "open-change-request", user.id, {"git_repository_id": repo_id}
    )


@pytest.mark.asyncio
async def test_a_missing_permission_is_reported_before_the_repository_rule(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = add_user(db, "nobody")
    grant_role(db, user, "viewer")
    repo_id = _repo(db, "templates")
    with pytest.raises(StepPermissionDenied) as caught:
        await _check(_runner(db, plugins), "git-push", user.id, {"git_repository_id": repo_id})
    assert "git.operations:execute" in str(caught.value)


# ----------------------------------------------------------------------- run start


def _validate(db: Session, plugins: PluginRegistryService, node: dict, user_id: int | None):
    service = WorkflowValidationService(db, plugins)
    service._settings_repo = MagicMock()
    return service.validate([node], [], acting_user_id=user_id).findings


def _push_node(repo_id: int) -> dict[str, Any]:
    return {
        "id": "n1",
        "data": {"kind": "git-push", "pluginConfig": {"git_repository_id": repo_id}},
    }


def test_run_start_reports_a_sensitive_repository_the_user_may_not_write(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _writer(db)
    repo_id = _repo(db, "templates")
    findings = [
        f
        for f in _validate(db, plugins, _push_node(repo_id), user.id)
        if f.code == "git_write_not_permitted"
    ]
    assert len(findings) == 1
    assert (findings[0].node_id, findings[0].tier, findings[0].severity) == ("n1", 2, "error")
    assert "templates" in findings[0].message


def test_run_start_reports_nothing_for_an_admin_or_an_ordinary_repository(
    db: Session, plugins: PluginRegistryService
) -> None:
    admin = _admin(db)
    writer = _writer(db)
    sensitive, ordinary = _repo(db, "templates"), _repo(db, "device_configs")
    codes = lambda findings: {f.code for f in findings}  # noqa: E731
    assert "git_write_not_permitted" not in codes(
        _validate(db, plugins, _push_node(sensitive), admin.id)
    )
    assert "git_write_not_permitted" not in codes(
        _validate(db, plugins, _push_node(ordinary), writer.id)
    )


def test_run_start_with_no_user_refuses_a_sensitive_repository(
    db: Session, plugins: PluginRegistryService
) -> None:
    repo_id = _repo(db, "templates")
    findings = _validate(db, plugins, _push_node(repo_id), None)
    assert "git_write_not_permitted" in {f.code for f in findings}


def test_a_workflow_that_never_writes_a_repository_does_not_read_the_repositories(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _writer(db)
    node = {"id": "n", "data": {"kind": "log-message", "pluginConfig": {}}}
    with patch.object(GitRepositoryService, "get_repository") as lookup:
        _validate(db, plugins, node, user.id)
    lookup.assert_not_called()

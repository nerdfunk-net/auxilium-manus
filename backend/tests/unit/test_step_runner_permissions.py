"""ENFORCE_RBAC phase 4: a step only executes while its user still holds what it needs.

Run start and schedule fire check the permissions of every step up front. A run can outlive them
(a Wait & Run approval hours later, a long fan-out), so ``StepRunner._execute_step`` checks again
right before each executor, for the user the run acts for. A denial is a step failure with its own
``permission`` error category and a ``permission_denied`` failure record.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.orm import Session

from models.failure import FailureInfo, failure_for_step_exception, failure_to_json
from models.runs import ErrorCategory
from models.workflow_context import StepOutcome, WorkflowContext
from repositories.plugin_repository import PluginRepository
from services.auth.rbac_service import RBACService
from services.execution.step_runner import StepRunner, classify_step_exception
from services.execution.step_runner.signals import StepPermissionDenied
from services.execution.step_runner.subgraph import _record_subgraph_node_error
from services.plugin_registry.plugin_registry_service import PluginRegistryService
from tests.unit._rbac_helpers import add_user, grant_role, override, rbac_session

REGISTRY = Path(__file__).resolve().parents[2] / "workflow_steps" / "registry.yaml"


@pytest.fixture(scope="module")
def plugins() -> PluginRegistryService:
    return PluginRegistryService(PluginRepository(REGISTRY))


@pytest.fixture
def db() -> Iterator[Session]:
    with rbac_session() as session:
        yield session


def _runner(db: Any, plugins: PluginRegistryService) -> StepRunner:
    runner = StepRunner.__new__(StepRunner)
    runner.db = db
    runner.repo = MagicMock()
    runner.artifact_service = MagicMock()
    runner.device_sessions = MagicMock()
    runner.plugin_registry = plugins
    runner._db_lock = asyncio.Lock()
    return runner


def _run(user_id: int | None) -> Any:
    return SimpleNamespace(id=1, uuid="run-uuid", triggered_by_id=user_id)


def _ssh_user(db: Session, *, active: bool = True):
    user = add_user(db, "op", active=active)
    grant_role(db, user, "viewer")
    override(db, user, "netmiko", "execute", granted=True)
    return user


async def _check(runner: StepRunner, step: str, run: Any, config: dict[str, Any] | None = None):
    plugin = runner.plugin_registry.get_plugin(step)
    assert plugin is not None
    await runner._assert_may_execute(plugin=plugin, config=config or {}, run=run)


# ------------------------------------------------------------- classification and records


def test_a_permission_denial_has_its_own_category_and_keeps_its_message() -> None:
    category, message = classify_step_exception(StepPermissionDenied("Step 'X' needs 'a.b:c'"))
    assert (category, message) == ("permission", "Step 'X' needs 'a.b:c'")


def test_a_permission_denial_is_recorded_as_permission_denied() -> None:
    failure = failure_for_step_exception(StepPermissionDenied("no"), category="permission")
    assert failure == FailureInfo(phase="auth", kind="permission_denied", hint="check_permissions")
    assert failure_to_json(failure) == {
        "phase": "auth",
        "kind": "permission_denied",
        "retryable": False,
        "hint": "check_permissions",
    }


def test_permission_is_a_run_error_category() -> None:
    assert "permission" in ErrorCategory.__args__  # type: ignore[attr-defined]


def test_a_denied_step_is_persisted_with_the_permission_category() -> None:
    captured: dict[str, Any] = {}
    runner = StepRunner.__new__(StepRunner)
    runner.repo = MagicMock()
    runner._db_lock = asyncio.Lock()
    runner.repo.update_step_result.side_effect = lambda result, **fields: captured.update(fields)

    async def deny(**_kwargs: Any) -> None:
        raise StepPermissionDenied("Step 'Run Command' needs the permission 'netmiko:execute'")

    async def go() -> bool:
        with (
            patch.object(
                runner,
                "_assemble_input_context",
                return_value=WorkflowContext(run_id="r", workflow_id="w"),
            ),
            patch.object(runner, "_execute_step", side_effect=deny),
        ):
            return await runner._execute_and_persist_node(
                node={"id": "n1", "data": {"kind": "run-command", "pluginConfig": {}}},
                run=SimpleNamespace(id=1, uuid="u"),
                workflow=SimpleNamespace(id=1),
                edges=[],
                step_outcomes={},
                step_result=SimpleNamespace(status="running"),
            )

    assert asyncio.run(go()) is False
    assert captured["status"] == "failed"
    assert captured["error_category"] == "permission"
    assert "netmiko:execute" in captured["error_message"]
    assert captured["failure"]["kind"] == "permission_denied"


def test_a_denied_fan_out_step_reports_the_permission_category() -> None:
    errors: dict[str, dict[str, Any]] = {}
    runner = MagicMock()
    _record_subgraph_node_error(
        runner,
        node_id="n1",
        step_type="run-command",
        run_id=1,
        exc=StepPermissionDenied("needs netmiko:execute"),
        step_errors=errors,
        step_outcomes={},
        initial_context=WorkflowContext(run_id="r", workflow_id="w"),
    )
    assert errors["n1"]["category"] == "permission"
    assert errors["n1"]["failure"]["kind"] == "permission_denied"


# --------------------------------------------------------------------- the check itself


@pytest.mark.asyncio
async def test_a_step_the_user_may_run_passes(db: Session, plugins: PluginRegistryService) -> None:
    user = _ssh_user(db)
    await _check(_runner(db, plugins), "run-command", _run(user.id))


@pytest.mark.asyncio
async def test_a_step_the_user_lacks_a_permission_for_is_denied(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = add_user(db, "viewer")
    grant_role(db, user, "viewer")
    with pytest.raises(StepPermissionDenied) as caught:
        await _check(_runner(db, plugins), "run-command", _run(user.id))
    assert "Run Command" in str(caught.value)
    assert "netmiko:execute" in str(caught.value)


@pytest.mark.asyncio
async def test_every_missing_permission_is_named(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = add_user(db, "viewer")
    grant_role(db, user, "viewer")
    with pytest.raises(StepPermissionDenied) as caught:
        await _check(_runner(db, plugins), "configure-replace-config", _run(user.id))
    for permission in ("sources.pyats:read", "sources.pyats:execute", "devices.config:replace"):
        assert permission in str(caught.value)


@pytest.mark.asyncio
async def test_the_step_configuration_decides_what_is_needed(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = add_user(db, "viewer")
    grant_role(db, user, "viewer")  # holds git.files:read, not export_files:read
    runner = _runner(db, plugins)
    await _check(runner, "read-from-file", _run(user.id), {"source": "git"})
    with pytest.raises(StepPermissionDenied) as caught:
        await _check(runner, "read-from-file", _run(user.id), {"source": "filesystem"})
    assert "export_files:read" in str(caught.value)


@pytest.mark.asyncio
async def test_a_permission_revoked_during_the_run_stops_the_next_step(
    db: Session, plugins: PluginRegistryService
) -> None:
    """No cache: the very next guarded step sees the change."""
    user = _ssh_user(db)
    runner = _runner(db, plugins)
    await _check(runner, "run-command", _run(user.id))
    override(db, user, "netmiko", "execute", granted=False)  # an admin revokes it mid-run
    with pytest.raises(StepPermissionDenied):
        await _check(runner, "run-command", _run(user.id))


@pytest.mark.asyncio
async def test_a_user_deactivated_during_the_run_stops_even_a_step_that_needs_nothing(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _ssh_user(db)
    runner = _runner(db, plugins)
    await _check(runner, "log-message", _run(user.id))
    user.is_active = False
    db.commit()
    with pytest.raises(StepPermissionDenied) as caught:
        await _check(runner, "log-message", _run(user.id))
    assert "no longer active" in str(caught.value)


@pytest.mark.asyncio
async def test_a_step_that_needs_nothing_never_reads_the_permissions(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = add_user(db, "viewer")
    grant_role(db, user, "viewer")
    with patch.object(RBACService, "get_user_permission_strings") as read:
        await _check(_runner(db, plugins), "log-message", _run(user.id))
    read.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("step", ["run-command", "log-message"])
async def test_a_run_without_a_user_executes_nothing(
    db: Session, plugins: PluginRegistryService, step: str
) -> None:
    """No user, no authority: not even a step that needs no permission."""
    with pytest.raises(StepPermissionDenied) as caught:
        await _check(_runner(db, plugins), step, _run(None))
    assert "no user" in str(caught.value)


@pytest.mark.asyncio
async def test_the_check_holds_the_database_lock(
    db: Session, plugins: PluginRegistryService
) -> None:
    """Sibling steps share one session, which is not safe for interleaved use."""
    user = _ssh_user(db)
    runner = _runner(db, plugins)
    await runner._db_lock.acquire()
    task = asyncio.ensure_future(_check(runner, "run-command", _run(user.id)))
    await asyncio.sleep(0.05)
    assert not task.done()
    runner._db_lock.release()
    await task


# ----------------------------------------------------------- wired in before the executor


def _wired(db: Session, plugins: PluginRegistryService) -> tuple[StepRunner, AsyncMock]:
    runner = _runner(db, plugins)
    executor = AsyncMock(
        return_value=[
            StepOutcome(name="success", context=WorkflowContext(run_id="r", workflow_id="w"))
        ]
    )
    return runner, executor


async def _execute(runner: StepRunner, executor: AsyncMock, user_id: int | None):
    with (
        patch.dict("services.execution.step_registry.STEP_REGISTRY", {"run-command": executor}),
        patch("services.execution.step_runner.runner.pre_step_guard"),
        patch("services.execution.step_runner.runner.post_step_guard"),
    ):
        return await runner._execute_step(
            step_type="run-command",
            config={},
            context=WorkflowContext(run_id="r", workflow_id="w"),
            run=_run(user_id),
            node_id="n1",
        )


@pytest.mark.asyncio
async def test_a_denied_step_never_reaches_its_executor(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = add_user(db, "viewer")
    grant_role(db, user, "viewer")
    runner, executor = _wired(db, plugins)
    with pytest.raises(StepPermissionDenied):
        await _execute(runner, executor, user.id)
    executor.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_permitted_step_reaches_its_executor(
    db: Session, plugins: PluginRegistryService
) -> None:
    user = _ssh_user(db)
    runner, executor = _wired(db, plugins)
    outcomes = await _execute(runner, executor, user.id)
    executor.assert_awaited_once()
    assert [outcome.name for outcome in outcomes] == ["success"]

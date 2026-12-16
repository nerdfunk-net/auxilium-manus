"""Start a persisted workflow through the real run path (Hatchet) and wait for it to finish."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from core.models.runs import WorkflowRun, WorkflowRunDeviceGroup, WorkflowStepResult
from models.runs import TERMINAL_RUN_STATUSES, WorkflowRunCreate
from repositories.run_repository import RunRepository
from services.execution.run_service import RunService

DEFAULT_TIMEOUT_SECONDS = 180


@dataclass(frozen=True)
class FinishedRun:
    run: WorkflowRun
    steps: dict[str, WorkflowStepResult]
    groups: list[WorkflowRunDeviceGroup]

    def devices(self, node_id: str, handle: str) -> set[str]:
        """Names of the devices that left step ``node_id`` through ``handle``."""
        outcome = (self.steps[node_id].output or {}).get("outcomes", {}).get(handle) or {}
        return {d["name"] for d in outcome.get("devices", {}).values()}

    def statuses(self) -> dict[str, str]:
        return {node_id: step.status for node_id, step in self.steps.items()}


def run_and_wait(
    session: Session,
    workflow_id: int,
    user_id: int,
    *,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    run_inputs: dict[str, Any] | None = None,
) -> FinishedRun:
    """Trigger a manual run and poll the database until it is finished.

    Raises ``TimeoutError`` with the last status, so a hung worker shows up as a failure of
    this test only.
    """
    request = WorkflowRunCreate(run_inputs=run_inputs or {})
    started = RunService(session).trigger_run(workflow_id, request, user_id)
    repo = RunRepository(session)
    deadline = time.monotonic() + timeout
    while True:
        session.expire_all()
        run = session.get(WorkflowRun, started.id)
        if run is not None and run.status in TERMINAL_RUN_STATUSES:
            break
        if time.monotonic() > deadline:
            raise TimeoutError(
                f"run {started.id} still {getattr(run, 'status', None)!r} after {timeout:.0f}s"
            )
        time.sleep(1)

    steps = {r.step_node_id: r for r in repo.get_step_results_for_run(run.id)}
    groups = (
        session.query(WorkflowRunDeviceGroup)
        .filter(WorkflowRunDeviceGroup.run_id == run.id)
        .order_by(WorkflowRunDeviceGroup.child_index)
        .all()
    )
    return FinishedRun(run=run, steps=steps, groups=groups)

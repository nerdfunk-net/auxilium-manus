"""A second trigger for a run that is already executing is rejected by the engine.

``WorkflowExecution`` carries a status-based idempotency key (``string(input.run_id)``), so a
second trigger for the same ``run_id`` (a lost trigger response that the SDK retries, a duplicate
dispatch) raises ``IdempotencyCollisionError`` naming the first engine run, and starts nothing.
Both ways of triggering are covered: the full workflow definition and the bare dispatch handle that
background-tier workflows use (the key lives in the definition the worker registered).

The second layer, the ``RunAlreadyStarted`` guard in ``execute_steps`` (reachable only through a
replay now), is covered by unit tests (``test_redelivered_run_is_skipped_...`` in
``test_workflow_run_lifecycle.py``).

The run is slow but succeeds: one healthy lab device (``show clock``, read-only) next to the
unreachable TEST-NET address whose connect is retried with a back-off, so the step takes ~30 s and
ends ``partial``, which does not fail the run (see ``test_fan_out_failure``).

Run with ``-s`` to see the timeline.
"""

from __future__ import annotations

import time

import pytest

import core.database as db_mod
from core.models.runs import WorkflowRun, WorkflowStepResult
from models.runs import TERMINAL_RUN_STATUSES, WorkflowRunCreate
from repositories.run_repository import RunRepository
from services.execution.run_service import RunService
from tests.integration.helpers import faults
from tests.integration.helpers.workflows import build_linear_workflow, edge, node

pytestmark = [
    pytest.mark.integration,
    pytest.mark.hatchet,
    pytest.mark.usefixtures("require_postgres", "require_cisco_device", "clean_tables"),
]

RETRY_BACKOFF = [10, 10]  # ~4 s connect timeout + 10 + 4 + 10 + 4, about 32 s in total
TIMEOUT_SECONDS = 150


@pytest.fixture
def session(hatchet_worker):
    s = db_mod.SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _stamp(t0: float, text: str) -> None:
    print(f"[{time.monotonic() - t0:6.1f}s] {text}", flush=True)


def _engine_status(hatchet_run_id: str) -> str:
    from hatchet.client import hatchet

    details = hatchet.runs.get(hatchet_run_id)
    tasks = ", ".join(f"{t.display_name.split('-')[0]}={t.status}" for t in details.tasks)
    return f"{details.run.status} ({tasks})"


def test_a_duplicate_trigger_is_rejected_and_the_running_run_is_left_alone(
    session, admin_user, ssh_credential
) -> None:
    healthy = faults.healthy_devices(1)
    slow_bad = faults.unreachable_device()
    wf = build_linear_workflow(
        session,
        creator_id=admin_user.id,
        nodes=[
            node("list", "get-from-list", faults.list_config(*healthy, slow_bad)),
            node(
                "cmd",
                "run-command",
                {
                    "credential_reference": ssh_credential,
                    "commands": ["show clock"],
                    "parser": "none",
                    "retry_backoff_seconds": RETRY_BACKOFF,
                },
            ),
        ],
        edges=[edge("list", "cmd")],
    )

    t0 = time.monotonic()
    request = WorkflowRunCreate(run_inputs={})
    started = RunService(session).trigger_run(wf.id, request, admin_user.id)
    run_id = started.id
    repo = RunRepository(session)

    # Wait until the first delivery is inside the slow step.
    deadline = time.monotonic() + 60
    while True:
        session.expire_all()
        steps = {r.step_node_id: r.status for r in repo.get_step_results_for_run(run_id)}
        if steps.get("cmd") == "running":
            break
        assert time.monotonic() < deadline, f"cmd never started: {steps}"
        time.sleep(0.5)
    run = session.get(WorkflowRun, run_id)
    first_engine_id = run.hatchet_run_id
    _stamp(t0, f"run {run_id} is in step cmd; first engine run {first_engine_id}")

    # The duplicates: the engine rejects both, and names the run that holds the key.
    from hatchet_sdk import IdempotencyCollisionError

    from hatchet.workflows.dispatch import _dispatch_handle, dispatch_workflow_run
    from hatchet.workflows.run_metadata import run_additional_metadata
    from hatchet.workflows.workflow_run import WorkflowRunInput, workflow

    metadata = run_additional_metadata(run_id=run_id, workflow_name=wf.name, trigger_type="manual")
    with pytest.raises(IdempotencyCollisionError) as full:
        workflow.run(
            WorkflowRunInput(run_id=run_id), wait_for_result=False, additional_metadata=metadata
        )
    assert full.value.existing_run_external_id == first_engine_id
    bare = _dispatch_handle(workflow.name)
    with pytest.raises(IdempotencyCollisionError) as handle:
        bare.run(
            WorkflowRunInput(run_id=run_id), wait_for_result=False, additional_metadata=metadata
        )
    assert handle.value.existing_run_external_id == first_engine_id
    # The app's dispatch helper turns the collision into the existing run id.
    assert dispatch_workflow_run(workflow, run_id, metadata) == first_engine_id
    _stamp(t0, "duplicate triggers rejected by the engine")

    seen: list[str] = []
    deadline = time.monotonic() + TIMEOUT_SECONDS
    while True:
        session.expire_all()
        run = session.get(WorkflowRun, run_id)
        steps = {r.step_node_id: r.status for r in repo.get_step_results_for_run(run_id)}
        view = f"run={run.status} steps={steps} | first={_engine_status(first_engine_id)}"
        if not seen or seen[-1] != view:
            _stamp(t0, view)
            seen.append(view)
        if run.status in TERMINAL_RUN_STATUSES and all(
            s in ("success", "partial", "failed", "skipped") for s in steps.values()
        ):
            break
        assert time.monotonic() < deadline, f"still not finished: {view}"
        time.sleep(1)

    # The first delivery may still be walking the devices after the row went terminal: wait for it.
    finish = time.monotonic() + 90
    while time.monotonic() < finish and not _engine_status(first_engine_id).startswith(
        ("COMPLETED", "FAILED", "CANCELLED")
    ):
        time.sleep(2)
    _stamp(t0, f"first engine run: {_engine_status(first_engine_id)}")
    time.sleep(3)  # let a late write from either delivery land
    session.expire_all()
    run = session.get(WorkflowRun, run_id)
    results = {
        r.step_node_id: (r.status, r.error_message)
        for r in session.query(WorkflowStepResult).filter(WorkflowStepResult.run_id == run_id)
    }
    _stamp(t0, f"final: run={run.status!r} error={run.error_message!r}")
    print("step results:", results)
    print("first engine run :", _engine_status(first_engine_id))

    # What a user should see: the duplicate is ignored, the real run finishes normally.
    assert run.status == "success", (run.status, run.error_message)
    assert results["cmd"][0] == "partial", results
    assert "delivered to a worker twice" not in (run.error_message or "")

"""A worker that is killed mid-run must fail the run, not make the engine replay it.

``execute_steps`` and ``execute_device_group`` are built with ``max_reassignments_allowed=0``
(doc/HATCHET_UPDATE.md). This test kills the whole test-worker process tree with SIGKILL while a
fan-out run is busy, lets the engine notice the lost heartbeat, then starts a worker again (the
workflow-level ``fail_run`` task needs one) and checks what the engine and the app did.

Nothing touches a lab device: the fan-out entries are the unreachable TEST-NET address, held open
by ``retry_backoff_seconds`` so the children are still running when the worker dies.

Slow (several minutes) and it kills a process, so it only runs with ``MANUS_ITEST_WORKER_LOSS=1``.
Run it with ``-s`` to see the timeline.
"""

from __future__ import annotations

import os
import signal
import subprocess
import time
from typing import Any, cast

import pytest

import core.database as db_mod
from core.models.runs import WorkflowRun, WorkflowRunDeviceGroup
from models.runs import TERMINAL_RUN_STATUSES, WorkflowRunCreate
from services.execution.run_service import RunService
from tests.integration.conftest import _advance_run_ids
from tests.integration.helpers import faults
from tests.integration.helpers import hatchet_worker as hw
from tests.integration.helpers.workflows import build_linear_workflow, edge, node

pytestmark = [
    pytest.mark.integration,
    pytest.mark.hatchet,
    pytest.mark.skipif(
        os.environ.get("MANUS_ITEST_WORKER_LOSS") != "1",
        reason="kills a worker and takes minutes: set MANUS_ITEST_WORKER_LOSS=1",
    ),
    pytest.mark.usefixtures("require_postgres", "require_cisco_device", "clean_tables"),
]

# Each child connects (fails in ~4 s), waits, retries: at least ~3 minutes in total.
RETRY_BACKOFF = [60, 60, 60]
HEARTBEAT_WAIT_SECONDS = 120  # the engine noticed after ~30 s when measured on 2026-12-17
AFTER_RESTART_SECONDS = 480


def _stamp(t0: float, text: str) -> None:
    print(f"[{time.monotonic() - t0:6.1f}s] {text}", flush=True)


def _children(pid: int) -> list[int]:
    out = subprocess.run(  # noqa: S603, S607 - fixed argv, exact parent pid
        ["pgrep", "-P", str(pid)], capture_output=True, text=True, check=False
    ).stdout
    return [int(p) for p in out.split()]


def _tree(pid: int) -> list[int]:
    found = [pid]
    for child in _children(pid):
        found.extend(_tree(child))
    return found


def _kill_tree(proc: subprocess.Popen) -> list[int]:
    """SIGKILL the worker and everything it started (the SDK's heartbeat runs in a child)."""
    pids = _tree(proc.pid)
    for pid in reversed(pids):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    return pids


def _engine_view(hatchet_run_id: str) -> tuple[list[str], list[str]]:
    """Task lines and event lines of the run as the engine reports them."""
    from hatchet.client import hatchet

    details = hatchet.runs.get(hatchet_run_id)
    tasks = [
        f"{t.display_name}: {getattr(t.status, 'value', t.status)} attempt={t.attempt} "
        f"retry={t.retry_count}"
        for t in details.tasks
    ]
    events = [
        f"{e.task_display_name}: {getattr(e.event_type, 'value', e.event_type)}"
        for e in details.task_events
    ]
    return tasks, events


def _workers() -> str:
    from hatchet.client import hatchet

    workers = cast(list[Any], hatchet.workers.list())
    return ", ".join(
        f"{w.name}={w.status.value if w.status else None}"
        for w in workers
        if w.name in hw.OWN_WORKER_NAMES and w.status and w.status.value == "ACTIVE"
    ) or "none active"


def test_a_killed_worker_fails_the_run_and_nothing_is_replayed(
    admin_user, ssh_credential, tmp_path
) -> None:
    _advance_run_ids()
    foreign = hw.foreign_active_workers(before_start=True)
    assert not foreign, f"another Hatchet worker is active: {foreign}"

    session = db_mod.SessionLocal()
    t0 = time.monotonic()
    devices = (faults.unreachable_device("itest-lost-1"), faults.unreachable_device("itest-lost-2"))
    wf = build_linear_workflow(
        session,
        creator_id=admin_user.id,
        nodes=[
            node(
                "list",
                "get-from-list",
                faults.list_config(
                    *devices,
                    fan_out={
                        "enabled": True,
                        "mode": "per_device",
                        "chunk_size": 1,
                        "max_concurrency": 10,
                    },
                ),
            ),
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
            node("join", "fan-in", {}),
        ],
        edges=[edge("list", "cmd"), edge("cmd", "join")],
    )

    with hw.running_worker(tmp_path / "worker-1") as proc:
        request = WorkflowRunCreate(run_inputs={})
        started = RunService(session).trigger_run(wf.id, request, admin_user.id)
        run_id = started.id
        _stamp(t0, f"run {run_id} started, waiting for the device groups to run")

        deadline = time.monotonic() + 90
        while True:
            session.expire_all()
            groups = (
                session.query(WorkflowRunDeviceGroup)
                .filter(WorkflowRunDeviceGroup.run_id == run_id)
                .all()
            )
            if len(groups) == len(devices) and all(g.status == "running" for g in groups):
                break
            assert time.monotonic() < deadline, f"children never ran: {[g.status for g in groups]}"
            time.sleep(1)

        run = session.get(WorkflowRun, run_id)
        assert run is not None and run.hatchet_run_id
        hatchet_run_id = run.hatchet_run_id
        _stamp(t0, f"children running; hatchet run {hatchet_run_id}")
        for line in _engine_view(hatchet_run_id)[0]:
            _stamp(t0, f"  engine before kill: {line}")

        pids = _kill_tree(proc)
        _stamp(t0, f"SIGKILL sent to worker process tree {pids}")

    # No worker is running now. The engine has to notice the missing heartbeat first.
    deadline = time.monotonic() + HEARTBEAT_WAIT_SECONDS
    last = ""
    while time.monotonic() < deadline:
        session.expire_all()
        run = session.get(WorkflowRun, run_id)
        assert run is not None
        tasks, events = _engine_view(hatchet_run_id)
        view = f"app={run.status} | workers: {_workers()} | tasks: {'; '.join(tasks)}"
        if view != last:
            _stamp(t0, view)
            last = view
        if any(t.startswith("execute_steps") and ": FAILED" in t for t in tasks):
            break
        time.sleep(5)
    else:
        pytest.fail(f"the engine did not fail execute_steps within {HEARTBEAT_WAIT_SECONDS}s")

    _stamp(t0, "starting a new worker so fail_run can execute")
    with hw.running_worker(tmp_path / "worker-2"):
        deadline = time.monotonic() + AFTER_RESTART_SECONDS
        last = ""
        while True:
            session.expire_all()
            run = session.get(WorkflowRun, run_id)
            assert run is not None
            tasks, events = _engine_view(hatchet_run_id)
            view = f"app={run.status} | tasks: {'; '.join(tasks)}"
            if view != last:
                _stamp(t0, view)
                last = view
            if run.status in TERMINAL_RUN_STATUSES:
                break
            assert time.monotonic() < deadline, f"run still {run.status!r}; {view}"
            time.sleep(5)

        tasks, events = _engine_view(hatchet_run_id)
        groups = (
            session.query(WorkflowRunDeviceGroup)
            .filter(WorkflowRunDeviceGroup.run_id == run_id)
            .order_by(WorkflowRunDeviceGroup.child_index)
            .all()
        )

    _stamp(t0, f"final run status={run.status!r} finished_at={run.finished_at}")
    print(f"error_message: {run.error_message}")
    print("device groups:", [(g.child_index, g.status, g.error_message) for g in groups])
    print("engine tasks:", *tasks, sep="\n  ")
    print("engine events:", *events, sep="\n  ")
    session.close()

    assert run.status == "failed"
    assert "worker stopped" in (run.error_message or "")
    # The engine hit the cap at the first reassignment: one start, no second assignment.
    steps = [e for e in events if e.startswith("execute_steps")]
    assert sum(e.endswith(": STARTED") for e in steps) == 1, steps
    assert any(e.endswith(": REASSIGNED") for e in steps), steps
    assert steps[0].endswith(": FAILED"), steps  # newest first
    assert all("attempt=1 " in t for t in tasks), tasks
    # fail_run closes the fan-out progress rows the killed children left open.
    assert [g.status for g in groups] == ["failed"] * len(devices), groups
    assert all("worker stopped" in (g.error_message or "") for g in groups), groups
    # The fan-out children (separate engine runs) failed on the cap too and were not replayed.
    from datetime import UTC, datetime, timedelta

    from hatchet.client import hatchet

    children = cast(
        list[Any],
        hatchet.runs.list(
            since=datetime.now(UTC) - timedelta(hours=1),
            additional_metadata={"parent_run_id": str(run_id)},
            only_tasks=False,
            include_payloads=False,
            limit=20,
        ),
    )
    assert len(children) == len(devices)
    for child in children:
        assert child.status == "FAILED", child.status
        assert "maximum reassignment" in (child.error_message or ""), child.error_message
        assert child.attempt == 1

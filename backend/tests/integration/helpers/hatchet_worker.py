"""A Hatchet worker for the integration tests, started and stopped by the test session.

It is the same worker as in development (``python -m hatchet.worker``), but it uses the
*test* database (``manus_test``) and its own data and log directories, and it registers as
``itest-worker``. It talks to the Hatchet engine of ``backend/.env``.

Only one worker should serve the engine while the tests run: a second worker (for example the
development worker, ``scripts/run_worker_dev.py``) would get some of the test runs and look for
them in the development database. ``assert_no_foreign_worker`` stops the session if one is active.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

WORKER_NAME = "itest-worker"
BACKGROUND_WORKER_NAME = "itest-background-worker"
OWN_WORKER_NAMES = frozenset({WORKER_NAME, BACKGROUND_WORKER_NAME})
BACKEND = Path(__file__).resolve().parents[3]
STARTUP_SECONDS = 60


class WorkerStartError(RuntimeError):
    """The test worker did not come up; the message holds the tail of its log."""


def worker_env(work_dir: Path, module: str = "hatchet.worker") -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        {
            "HATCHET_WORKER_NAME": WORKER_NAME,
            "HATCHET_DYNAMIC_WORKER_NAME": BACKGROUND_WORKER_NAME,
            "ITEST_WORKER_MODULE": module,
            "MANUS_PROCESS_ROLE": "worker",
            "DATA_DIRECTORY": str(work_dir / "data"),
            "LOG_DIRECTORY": str(work_dir / "logs"),
            "PYTHONPATH": str(BACKEND),
        }
    )
    return env


def _log_tail(path: Path, lines: int = 25) -> str:
    try:
        return "\n".join(path.read_text(errors="replace").splitlines()[-lines:])
    except OSError:
        return "(no log)"


@contextmanager
def running_worker(
    work_dir: Path, module: str = "hatchet.worker"
) -> Iterator[subprocess.Popen]:
    """Start a worker with ``work_dir`` as cwd, wait until it is up, stop it afterwards.

    ``module`` is ``hatchet.worker`` (the live worker) or ``hatchet.dynamic_worker`` (the
    background-tier worker, which registers the published workflows that exist at its start).
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / "data").mkdir(exist_ok=True)
    log_path = work_dir / "worker.out"
    with log_path.open("wb") as log:
        proc = subprocess.Popen(  # noqa: S603 — fixed argv, no shell
            [sys.executable, "-m", "tests.integration.helpers.worker_main"],
            cwd=work_dir,
            env=worker_env(work_dir, module),
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    try:
        deadline = time.monotonic() + STARTUP_SECONDS
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise WorkerStartError(f"worker exited early:\n{_log_tail(log_path)}")
            if _is_up(log_path):
                break
            time.sleep(0.5)
        else:
            raise WorkerStartError(
                f"worker not up after {STARTUP_SECONDS}s:\n{_log_tail(log_path)}"
            )
        yield proc
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)


def _is_up(log_path: Path) -> bool:
    try:
        text = log_path.read_text(errors="replace").lower()
    except OSError:
        return False
    return "starting worker" in text or "worker started" in text or "waiting for" in text


def foreign_active_workers(*, before_start: bool = False) -> list[str]:
    """Names of active Hatchet workers on the engine other than ours (see the module docstring).

    ``before_start=True`` is for the check made before this session starts its own worker: an
    active ``itest-worker`` is then one an earlier, killed session left behind, so it counts too.
    """
    from hatchet.client import hatchet

    workers = hatchet.workers.list().rows or []
    return sorted(
        {
            w.name
            for w in workers
            if w.status.value == "ACTIVE" and (before_start or w.name not in OWN_WORKER_NAMES)
        }
    )

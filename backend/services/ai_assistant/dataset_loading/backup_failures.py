"""Devices whose newest backup run failed, so that a list of backup dates does not hide it
(GENERIC_QUERY.md §66.25). The server says this, not the model."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from services.datasets.config_backups import InventoryDevice
from services.datasets.runs import (
    DONE_STATUSES,
    RUN_WINDOW,
    RunScope,
    RunSeen,
    build_rows,
)

logger = logging.getLogger(__name__)

# The permission the runs of a workflow are read under.
RUNS_READ = "workflow_runs:read"
# The note speaks about last_checked, so it also needs that field's permission.
NOTE_PERMISSIONS = frozenset({RUNS_READ, "device_data:read"})
MAX_NAMED = 10
_OPEN_RUNS = frozenset({"pending", "running", "paused"})
_UNCHECKED = "Whether the last backup run failed for a device could not be checked."

History = Callable[[RunScope, Collection[str] | None], list[RunSeen]]


@dataclass(frozen=True)
class BackupFailures:
    note: str | None = None
    refs: frozenset[str] = frozenset()


async def last_run_failures(
    load_history: History,
    keys: Collection[str],
    devices: Sequence[InventoryDevice],
    wanted: Collection[str],
    shared: frozenset[str],
) -> BackupFailures:
    """``keys`` are the repositories' marker keys; without one no run counts as a backup run.
    ``devices`` is the loaded inventory (names are matched against all of it), ``wanted`` the ids
    of the devices the query is about."""
    if not keys or not wanted:
        return BackupFailures()
    try:
        history = await asyncio.to_thread(load_history, RunScope(backup_workflow=True), keys)
        checked = _last_finished(history, devices, wanted, shared)
    except Exception:  # an extra hint must not take down the answer
        logger.exception("AI assistant: could not read the backup runs")
        return BackupFailures(note=_UNCHECKED)
    notes = []
    if checked.failed:
        notes.append(_failed_note(checked.failed))
    if checked.uncertain:
        notes.append(
            f"For {checked.uncertain} device(s) it cannot be told whether the last backup run "
            f"failed: only the {RUN_WINDOW} newest backup runs are read (dataset runs)."
        )
    if any(run.status in _OPEN_RUNS for run in history):
        notes.append("A backup run is still open; only finished runs were checked.")
    refs = frozenset(f"run:{row['run_id']}" for row in checked.failed)
    return BackupFailures(" ".join(notes) or None, refs)


@dataclass(frozen=True)
class _Checked:
    failed: list[dict[str, Any]]
    # Devices whose newest run may be one that was not read.
    uncertain: int


def _last_finished(
    history: Sequence[RunSeen],
    devices: Sequence[InventoryDevice],
    wanted: Collection[str],
    shared: frozenset[str],
) -> _Checked:
    """The row of every wanted device whose newest finished run that contained it failed before
    the backup was recorded. ``history`` is newest first."""
    pending = set(wanted)
    failed: list[dict[str, Any]] = []
    uncertain = 0
    since = _complete_since(history)
    now = datetime.now(UTC)
    for run in history:
        if not pending:
            break
        if run.status not in DONE_STATUSES:
            continue
        # The rows of one run are in the order of ``devices``; names need not be unique.
        rows = build_rows([run], devices, now=now, shared=shared).rows
        for device, row in zip(devices, rows, strict=True):
            if device.device_id not in pending or row["participation"] not in ("ok", "failed"):
                continue
            pending.remove(device.device_id)
            if since is not None and (run.started is None or run.started < since):
                uncertain += 1
            elif row["participation"] == "failed" and row["stored_backup_marker"] is not True:
                failed.append(row)
    if since is not None:
        uncertain += len(pending)
    return _Checked(sorted(failed, key=lambda row: str(row["device_name"])), uncertain)


def _complete_since(history: Sequence[RunSeen]) -> datetime | None:
    """From when on ``history`` holds every backup run; ``None`` when it holds them all.

    A full window was cut per workflow, so a workflow may have unread runs older than the oldest
    one read of it."""
    if len(history) < RUN_WINDOW:
        return None
    oldest: dict[int, datetime] = {}
    for run in history:
        if run.started is None:
            continue
        oldest[run.workflow_id] = min(run.started, oldest.get(run.workflow_id, run.started))
    return max(oldest.values(), default=None)


def _failed_note(failed: Sequence[dict[str, Any]]) -> str:
    named = "; ".join(_line(row) for row in failed[:MAX_NAMED])
    if len(failed) > MAX_NAMED:
        named += f"; and {len(failed) - MAX_NAMED} more (dataset runs)"
    return (
        f"The last finished backup run FAILED for {len(failed)} device(s): {named}. Tell the "
        "user; their last_checked does not come from that run."
    )


def _line(row: dict[str, Any]) -> str:
    cause = " ".join(str(row[k]) for k in ("failure_phase", "failure_kind") if row[k])
    parts = [f"run {row['run_id']}", str(row["workflow"]), str(row["started"])]
    if row["failed_step"]:
        parts.append(f"step {row['failed_step']}")
    if cause:
        parts.append(cause)
    return f"{row['device_name']} ({', '.join(parts)})"

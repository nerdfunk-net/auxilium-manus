"""Rows of the dataset ``runs``: inventory devices against the newest visible runs."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from services.ai_assistant.dataset_loading.common import (
    LoadedRows,
    list_inventory,
    only_ids,
    shared_names,
)
from services.datasets.config_backups import InventoryDevice
from services.datasets.query import DatasetError
from services.datasets.runs import (
    MARKER_FIELDS,
    RUN_WINDOW,
    BuiltRows,
    RunScope,
    RunSeen,
    build_rows,
)

_NO_MARKER_KEY = "No backup repository has a backup marker key, so backups cannot be recognised"


@dataclass(frozen=True)
class RunSources:
    context: Callable[[], Awaitable[Any]]
    load_repositories: Callable[[], list[dict[str, Any]]]
    # Blocking: (scope, marker keys or None) -> the runs.
    load_history: Callable[[RunScope, Collection[str] | None], list[RunSeen]]


async def load_runs(
    sources: RunSources,
    fields: Collection[str],
    scope: RunScope,
    names: Collection[str] | None,
    ids: Collection[str] | None,
    keep: Callable[[dict[str, Any]], bool] | None,
) -> LoadedRows:
    if names is not None and not names:
        return LoadedRows([], (), frozenset(), {})
    ctx = await sources.context()
    listed = await list_inventory(ctx, names)
    found = only_ids(listed, ids)
    shared = shared_names(listed)
    devices = [
        InventoryDevice(
            row["id"],
            row.get("name") or "",
            row["location_path"],
            (row.get("platform") or {}).get("name"),
        )
        for row in found
    ]
    keys, notes = await _marker_keys(sources, fields, scope)
    history = await asyncio.to_thread(sources.load_history, scope, keys)
    now = datetime.now(UTC)
    built = (
        build_rows(history, devices, now=now, shared=shared)
        if keep is None
        else build_rows(history, devices, now=now, keep=keep, shared=shared)
    )
    notes += _notes(history, built, everything=names is None and ids is None)
    source_id = getattr(ctx, "source_id", None)
    refs = {f"run:{run.run_id}" for run in history}
    if source_id:
        refs.add(f"nautobot:{source_id}")
    return LoadedRows(
        rows=built.rows,
        notes=tuple(notes),
        refs=frozenset(refs),
        device_ids={d.name: d.device_id for d in devices if d.name not in shared},
    )


async def _marker_keys(
    sources: RunSources, fields: Collection[str], scope: RunScope
) -> tuple[frozenset[str] | None, list[str]]:
    """The repositories' marker keys, read only when the query asks about backups."""
    if not MARKER_FIELDS & set(fields):
        return None, []
    repositories = await asyncio.to_thread(sources.load_repositories)
    keys = frozenset(
        key for r in repositories if (key := (r.get("backup_marker_key") or "").strip())
    )
    if keys:
        return keys, []
    if scope.backup_workflow is not None:
        raise DatasetError(_NO_MARKER_KEY)
    return None, [f"{_NO_MARKER_KEY}: backup_workflow and stored_backup_marker are empty."]


def _notes(history: Sequence[RunSeen], built: BuiltRows, *, everything: bool) -> list[str]:
    if not history:
        return [
            "No stored run you may see matches. Old runs are deleted after the retention time, "
            "so this does not mean a workflow never ran."
        ]
    notes = []
    if len(history) == RUN_WINDOW:
        workflows = len({run.workflow_id for run in history})
        notes.append(
            f"Only {RUN_WINDOW} matching runs of {workflows} workflow(s) were read, the newest of "
            "each workflow first; others are not in the answer. Narrow with workflow, "
            "backup_workflow or started."
        )
    if built.by_name:
        notes.append("Some devices were matched to a run by name (another inventory source).")
    if everything and built.outside:
        notes.append(f"A run contains up to {built.outside} devices that are not in the inventory.")
    return notes

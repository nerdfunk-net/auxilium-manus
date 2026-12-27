"""Rows of the dataset ``config_backups``: inventory devices against the backup repositories."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from services.ai_assistant.config_backup import ConfigBackupError, contexts_of, render_path
from services.ai_assistant.dataset_loading.backup_failures import (
    NOTE_PERMISSIONS,
    History,
    last_run_failures,
)
from services.ai_assistant.dataset_loading.common import (
    LoadedRows,
    list_inventory,
    only_ids,
    shared_names,
)
from services.datasets.config_backups import (
    CONFIG_BACKUPS,
    FILE_FIELDS,
    MARKER_FIELDS,
    FileKey,
    InventoryDevice,
    build_rows,
    scan_files,
)
from services.datasets.query import DatasetError
from services.workflow_context.placeholder_template import render_placeholder_template

logger = logging.getLogger(__name__)

_KINDS = ("running", "startup")

Checkout = Callable[[dict[str, Any]], AbstractAsyncContextManager[Path]]


@dataclass(frozen=True)
class BackupSources:
    """What the loader reads from, as the reader provides it."""

    context: Callable[[], Awaitable[Any]]
    checkout: Checkout
    load_repositories: Callable[[], list[dict[str, Any]]]
    load_markers: Callable[[str, Sequence[str]], dict[str, datetime]]
    # ``None`` when the user may not be told about failed backup runs.
    load_history: History | None = None


async def load_config_backups(
    sources: BackupSources,
    fields: Collection[str],
    names: Collection[str] | None,
    ids: Collection[str] | None,
    keep: Callable[[dict[str, Any]], bool] | None = None,
) -> LoadedRows:
    """``keep`` is the query's filter; the failure note covers only devices with a row it
    accepts. The rows returned are not cut."""
    repositories = [
        r
        for r in await asyncio.to_thread(sources.load_repositories)
        if any(_template(r, kind) for kind in _KINDS)
    ]
    if not repositories:
        raise DatasetError("No git repository has a config path configured")
    source_id, devices, contexts, shared = await _devices(sources, names, ids)
    _check_size(devices, repositories)
    rows: list[dict[str, Any]] = []
    notes: list[str] = []
    wanted: set[str] = set()
    now = datetime.now(UTC)
    for repository in repositories:
        more_rows, more_notes = await _rows_of(
            sources, repository, devices, contexts, fields, now, shared
        )
        rows.extend(more_rows)
        notes.extend(more_notes)
        wanted |= _kept_ids(more_rows, devices, keep)
    loaded = _loaded(rows, notes, devices, repositories, source_id, shared)
    # Only a query about the state of a backup is told. Those fields need the content switch,
    # which the caller has therefore checked.
    if not (FILE_FIELDS | MARKER_FIELDS) & set(fields):
        return loaded
    return await _with_failures(sources, loaded, repositories, devices, wanted, shared)


def _kept_ids(
    rows: Sequence[dict[str, Any]],
    devices: Sequence[InventoryDevice],
    keep: Callable[[dict[str, Any]], bool] | None,
) -> set[str]:
    """The devices with a row ``keep`` accepts; ``rows`` are those of one repository, in the
    order of ``devices``, as many for each."""
    if not rows:
        return set()
    each = len(rows) // len(devices)
    return {
        devices[index // each].device_id
        for index, row in enumerate(rows)
        if keep is None or keep(row)
    }


async def _with_failures(
    sources: BackupSources,
    loaded: LoadedRows,
    repositories: Sequence[Mapping[str, Any]],
    devices: Sequence[InventoryDevice],
    wanted: Collection[str],
    shared: frozenset[str],
) -> LoadedRows:
    if sources.load_history is None:
        return loaded
    keys = frozenset(
        key for r in repositories if (key := (r.get("backup_marker_key") or "").strip())
    )
    found = await last_run_failures(sources.load_history, keys, devices, wanted, shared)
    if found.note is None:
        return loaded
    return replace(
        loaded,
        notes=(found.note, *loaded.notes),
        refs=loaded.refs | found.refs,
        permissions=NOTE_PERMISSIONS,
    )


async def _rows_of(
    sources: BackupSources,
    repository: dict[str, Any],
    devices: Sequence[InventoryDevice],
    contexts: Mapping[str, Any],
    fields: Collection[str],
    now: datetime,
    shared: frozenset[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    kinds = [k for k in _KINDS if _template(repository, k)]
    files: dict[FileKey, Any] = {}
    notes: list[str] = []
    if FILE_FIELDS & set(fields):
        files, notes = await _scan(sources, repository, kinds, contexts)
    markers: dict[str, datetime] = {}
    if MARKER_FIELDS & set(fields):
        markers, more = await _markers(sources, repository, devices, contexts, shared)
        notes = [*notes, *more]
    rows = build_rows(
        devices, kinds, str(repository["name"]), files=files, markers=markers, now=now
    )
    return rows, notes


async def _devices(
    sources: BackupSources, names: Collection[str] | None, ids: Collection[str] | None
) -> tuple[str | None, list[InventoryDevice], dict[str, Any], frozenset[str]]:
    if names is not None and not names:
        return None, [], {}, frozenset()
    ctx = await sources.context()
    listed = await list_inventory(ctx, names)
    found = only_ids(listed, ids)
    source_id = getattr(ctx, "source_id", None)
    devices = [
        InventoryDevice(
            row["id"],
            row.get("name") or "",
            row["location_path"],
            (row.get("platform") or {}).get("name"),
        )
        for row in found
    ]
    contexts = contexts_of(source_id, found)
    return source_id, devices, contexts, shared_names(listed)


async def _scan(
    sources: BackupSources,
    repository: dict[str, Any],
    kinds: list[str],
    contexts: Mapping[str, Any],
) -> tuple[dict[FileKey, Any], list[str]]:
    paths, reasons = _backup_paths(repository, kinds, contexts)
    try:
        async with sources.checkout(repository) as root:
            files = await asyncio.to_thread(scan_files, root, paths)
    except Exception as exc:
        logger.exception("AI assistant: config backup dataset could not read a repository")
        raise DatasetError("The repository could not be updated or read") from exc
    unknown = len(contexts) * len(kinds) - len(files)
    if not unknown:
        return files, []
    why = f" ({'; '.join(sorted(reasons))})" if reasons else ""
    return files, [
        f"Repository '{repository['name']}': the backup file of {unknown} row(s) cannot be "
        f"determined{why}, so their has_backup is unknown (neither true nor false)."
    ]


async def _markers(
    sources: BackupSources,
    repository: dict[str, Any],
    devices: Sequence[InventoryDevice],
    contexts: Mapping[str, Any],
    shared: frozenset[str],
) -> tuple[dict[str, datetime], list[str]]:
    template = (repository.get("backup_marker_key") or "").strip()
    if not template:
        return {}, [
            f"Repository '{repository['name']}' has no backup marker key, so last_checked "
            "is unknown for its rows: only the last change is known."
        ]
    by_key: dict[str, list[InventoryDevice]] = {}
    ambiguous = 0
    for device in devices:
        if device.name in shared:
            ambiguous += 1
            continue
        key = render_placeholder_template(template, contexts[device.device_id]).strip()
        if key:
            by_key.setdefault(key, []).append(device)
    markers: dict[str, datetime] = {}
    for key, members in by_key.items():
        found = await asyncio.to_thread(sources.load_markers, key, [d.name for d in members])
        markers |= {d.device_id: found[d.name] for d in members if d.name in found}
    notes = []
    if ambiguous:
        notes.append(
            f"{ambiguous} devices share their name with another one; their last_checked "
            "is left empty because the marker is stored by name."
        )
    return markers, notes


def _backup_paths(
    repository: Mapping[str, Any], kinds: Sequence[str], contexts: Mapping[str, Any]
) -> tuple[dict[FileKey, str], set[str]]:
    """The path of every device and kind that has one, and why the others have none."""
    paths: dict[FileKey, str] = {}
    reasons: set[str] = set()
    for device_id, context in contexts.items():
        for kind in kinds:
            try:
                paths[(device_id, kind)] = render_path(_template(repository, kind), context)
            except ConfigBackupError as exc:
                reasons.add(str(exc))
    return paths, reasons


def _check_size(
    devices: Sequence[InventoryDevice], repositories: Sequence[Mapping[str, Any]]
) -> None:
    """Too many rows is an error, never a cut list; checked before any repository is read."""
    total = len(devices) * sum(bool(_template(r, k)) for r in repositories for k in _KINDS)
    if total > CONFIG_BACKUPS.max_rows:
        raise DatasetError(
            f"The dataset would have {total} rows, more than {CONFIG_BACKUPS.max_rows}"
        )


def _loaded(
    rows: list[dict[str, Any]],
    notes: list[str],
    devices: Sequence[InventoryDevice],
    repositories: Sequence[Mapping[str, Any]],
    source_id: str | None,
    shared: frozenset[str],
) -> LoadedRows:
    refs = {f"config-search:{r['name']}" for r in repositories}
    if source_id:
        refs.add(f"nautobot:{source_id}")
    return LoadedRows(
        rows=rows,
        notes=tuple(notes),
        refs=frozenset(refs),
        device_ids={d.name: d.device_id for d in devices if d.name not in shared},
    )


def _template(repository: Mapping[str, Any], kind: str) -> str:
    return (repository.get(f"config_path_{kind}") or "").strip()

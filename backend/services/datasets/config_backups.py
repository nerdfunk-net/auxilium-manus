"""The dataset ``config_backups``: one row per inventory device, kind and repository, also for
devices without a backup file (doc/ai_toolchain/GENERIC_QUERY.md §66.8)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from services.datasets.definition import DatasetDef, FieldDef
from services.datasets.git_history import newest_commit_times
from services.git import safe_read

FILE_FIELDS = frozenset({"has_backup", "last_changed", "age_days"})
MARKER_FIELDS = frozenset({"last_checked", "checked_age_days"})
MAX_ROWS = 5000
_SECONDS_PER_DAY = 86400

CONFIG_BACKUPS = DatasetDef(
    name="config_backups",
    label="Configuration backups",
    description=(
        "One row per inventory device, configuration kind (running, startup) and backup "
        "repository, also for devices that have no backup file."
    ),
    base_permissions=frozenset({"git.files:read", "sources.nautobot:read"}),
    base_sharing=frozenset({"inventory"}),
    max_rows=MAX_ROWS,
    fields=(
        FieldDef("device_name", "string", "Inventory name of the device.", "inventory"),
        FieldDef(
            "location",
            "string",
            "Location of the device, as a path. eq / in also match "
            "every location below the named one.",
            "inventory",
            hierarchy=True,
        ),
        FieldDef("platform", "string", "Platform of the device in the inventory.", "inventory"),
        FieldDef("kind", "string", "'running' or 'startup'.", "content"),
        FieldDef("repository", "string", "Git repository that holds the backup.", "content"),
        FieldDef(
            "has_backup",
            "boolean",
            "Whether a backup file exists. Empty when the file path cannot be built for the "
            "device.",
            "content",
        ),
        FieldDef(
            "last_changed",
            "string",
            "Time (ISO 8601, UTC) of the newest commit that CHANGED the backup file. It is NOT "
            "the time of the last backup: an unchanged configuration creates no commit.",
            "content",
        ),
        FieldDef("age_days", "number", "Whole days since last_changed.", "content"),
        FieldDef(
            "last_checked",
            "string",
            "Time (ISO 8601, UTC) the backup workflow last stored its marker for the device: the "
            "last backup run that reached the marker step. Empty when there is no marker.",
            "content",
            "device_data:read",
        ),
        FieldDef(
            "checked_age_days",
            "number",
            "Whole days since last_checked; empty (not large) for a device never checked.",
            "content",
            "device_data:read",
        ),
    ),
)


@dataclass(frozen=True)
class InventoryDevice:
    device_id: str
    name: str
    location: str
    platform: str | None


FileKey = tuple[str, str]  # (device id, kind)
FileState = tuple[bool, datetime | None]  # (file exists, last change)


def scan_files(root: Path, paths: Mapping[FileKey, str]) -> dict[FileKey, FileState]:
    """Which backup files exist and when each last changed. Blocking (file system and git).

    A path that leaves the repository or crosses a link gets no entry: unknown, not missing.
    """
    existing: dict[FileKey, str] = {}
    states: dict[FileKey, FileState] = {}
    for key, relative in paths.items():
        try:
            target = safe_read.contain(root, relative)
        except safe_read.SafeReadError:  # noqa: S112 - no entry: unknown, not missing
            continue
        if target.is_file():
            existing[key] = relative
        else:
            states[key] = (False, None)
    times = newest_commit_times(root, set(existing.values()))
    return states | {key: (True, times.get(path)) for key, path in existing.items()}


def build_rows(
    devices: Sequence[InventoryDevice],
    kinds: Sequence[str],
    repository: str,
    *,
    files: Mapping[FileKey, FileState],
    markers: Mapping[str, datetime],
    now: datetime,
) -> list[dict[str, Any]]:
    """``markers`` is by device id."""
    rows = []
    for device in devices:
        checked = markers.get(device.device_id)
        for kind in kinds:
            exists, changed = files.get((device.device_id, kind), (None, None))
            rows.append(
                {
                    "device_name": device.name,
                    "location": device.location or None,
                    "platform": device.platform,
                    "kind": kind,
                    "repository": repository,
                    "has_backup": exists,
                    "last_changed": changed.isoformat() if changed else None,
                    "age_days": _days(changed, now),
                    "last_checked": checked.isoformat() if checked else None,
                    "checked_age_days": _days(checked, now),
                }
            )
    return rows


def _days(since: datetime | None, now: datetime) -> int | None:
    if since is None:
        return None
    return max(0, int((now - since).total_seconds() // _SECONDS_PER_DAY))

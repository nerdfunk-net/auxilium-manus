"""Artifact ids, and the run folder an id names.

``<run uuid without hyphens>.<16 hex>``: the id alone says which run folder holds the files, and it
fits the 64 characters of ``change_requests.diff_artifact_id``. Ids without a dot are older
artifacts, stored flat in the artifacts directory.
"""

from __future__ import annotations

import re
from uuid import UUID, uuid4

_UUID = r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}"
_SUFFIX = r"[0-9a-f]{16}"
_ANY_CASE_SUFFIX = r"[0-9a-fA-F]{16}"
_RUN_NAME = re.compile(r"[A-Za-z0-9_-]+")
_COMPACT_UUID = re.compile(r"[0-9a-f]{32}")
_GROUPED_ID = re.compile(rf"([A-Za-z0-9_-]+)\.{_SUFFIX}")

# What a caller from outside (REST, the assistant) may send: a current or an older id, in any
# case. The files are named in lower case, so the caller lower-cases it before the lookup.
ARTIFACT_ID_PATTERN = re.compile(rf"^(?:{_UUID}|[0-9a-fA-F]{{32}}\.{_ANY_CASE_SUFFIX})$")


def is_run_folder_name(run_id: str) -> bool:
    return _RUN_NAME.fullmatch(run_id) is not None


def is_run_uuid(name: str) -> bool:
    """Whether ``name`` is a run uuid as the database stores it (lower case, hyphenated)."""
    try:
        return str(UUID(name)) == name
    except ValueError:
        return False


def new_artifact_id(run_id: str) -> str:
    if not is_run_folder_name(run_id):
        raise ValueError("The run id cannot name an artifact folder")
    key = run_id.replace("-", "") if is_run_uuid(run_id) else run_id
    artifact_id = f"{key}.{uuid4().hex[:16]}"
    # Store, delete and sweep all name the folder ``run_id``: the id must lead back to it.
    if run_folder_of(artifact_id) != run_id:
        raise ValueError("The run id cannot name an artifact folder")
    return artifact_id


def run_folder_of(artifact_id: str) -> str | None:
    """The folder of the run that owns ``artifact_id``; ``None`` for a flat (older) id."""
    match = _GROUPED_ID.fullmatch(artifact_id)
    if match is None:
        return None
    key = match.group(1)
    return str(UUID(hex=key)) if _COMPACT_UUID.fullmatch(key) else key

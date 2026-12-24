"""Files one step hands to a later one that belong to the run, not to a device.

A producing step (generate-report) stores the bytes with ``ArtifactService.store_file`` and lists
them in the context metadata under ``<node_id>.run_files``, so they survive branch merges and
Fan In; a consuming step (send-mail) collects every list.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from models.workflow_context import ArtifactRef, WorkflowContext

_SUFFIX = ".run_files"
# ``attachment``: a file to deliver. ``body``: Markdown that can be the text of a message.
RunFileRole = Literal["attachment", "body"]


@dataclass(frozen=True)
class RunFile:
    name: str
    role: RunFileRole
    ref: ArtifactRef


def with_run_files(
    context: WorkflowContext, node_id: str, files: Sequence[RunFile]
) -> WorkflowContext:
    """A copy of ``context`` that lists ``files`` as the output of ``node_id``."""
    entries = [
        {"name": f.name, "role": f.role, "ref": f.ref.model_dump(mode="json")} for f in files
    ]
    return context.model_copy(
        update={"metadata": {**context.metadata, f"{node_id}{_SUFFIX}": entries}}
    )


def collect_run_files(context: WorkflowContext) -> list[RunFile]:
    """Every file earlier steps listed, in the order they were added."""
    return [
        RunFile(
            name=entry["name"], role=entry["role"], ref=ArtifactRef.model_validate(entry["ref"])
        )
        for key, entries in context.metadata.items()
        if key.endswith(_SUFFIX)
        for entry in entries
    ]

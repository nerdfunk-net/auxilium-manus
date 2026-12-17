"""Hatchet ``additional_metadata`` for the runs we trigger.

Hatchet names a run ``<workflow name>-<timestamp>`` and the SDK offers no per-run display name,
so ``additional_metadata`` is what makes a run findable in the Hatchet dashboard (shown on the run
and filterable). Values must be strings.
"""

from __future__ import annotations


def run_additional_metadata(
    *,
    run_id: int,
    workflow_name: str | None,
    trigger_type: str,
    parent_run_id: int | None = None,
) -> dict[str, str]:
    """``additional_metadata`` for dispatching one ``WorkflowRun`` into the engine."""
    metadata = {"run_id": str(run_id), "trigger_type": trigger_type}
    if workflow_name:
        metadata["workflow_name"] = workflow_name
    if parent_run_id is not None:
        metadata["parent_run_id"] = str(parent_run_id)
    return metadata


def device_group_additional_metadata(*, parent_run_id: int, child_index: int) -> dict[str, str]:
    """``additional_metadata`` for one fan-out child (``DeviceGroupExecution``)."""
    return {
        "run_id": str(parent_run_id),
        "parent_run_id": str(parent_run_id),
        "child_index": str(child_index),
        "trigger_type": "fan_out",
    }

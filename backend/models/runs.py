from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

RunStatus = Literal["pending", "running", "paused", "success", "failed", "cancelled"]
# configuration: the step/run raised a ValueError — almost always a fixable setup
#   problem (missing/invalid config, bad reference) and the message is safe to show.
# execution: the step/run raised a RuntimeError — a step-defined "this run failed"
#   condition (e.g. device unreachable); message is safe to show but not user-fixable
#   by editing the workflow.
# permission: the user the run acts for no longer holds a permission the step needs, or is no
#   longer active (``StepPermissionDenied``, checked just before each step); the message names
#   the step and the permission, and an administrator grants it (doc/plans/ENFORCE_RBAC.md).
# internal: an unexpected exception type — message is withheld to avoid leaking
#   internals; only the error_id (correlatable with worker logs) is shown.
ErrorCategory = Literal["configuration", "execution", "internal", "permission"]
RunListStatusFilter = Literal[
    "pending", "running", "paused", "success", "failed", "cancelled", "skipped"
]
StepStatus = Literal["pending", "running", "success", "partial", "failed", "skipped"]
TriggerType = Literal["manual", "scheduled", "webhook"]

RUN_LIST_STATUS_FILTERS: frozenset[str] = frozenset(
    ["pending", "running", "paused", "success", "failed", "cancelled", "skipped"]
)
RUN_STATUS_FILTERS: frozenset[str] = frozenset(
    ["pending", "running", "paused", "success", "failed", "cancelled"]
)
# Safe to purge via retention — never delete pending/running/paused runs.
TERMINAL_RUN_STATUSES: frozenset[str] = frozenset(["success", "failed", "cancelled"])


class WorkflowRunCreate(BaseModel):
    device_ids: list[str] = []
    trigger_type: TriggerType = "manual"
    # Values supplied for the workflow's declared static_attributes.
    # Validated/defaulted server-side — see run_input_validation.resolve_run_inputs.
    run_inputs: dict[str, Any] = {}


class WorkflowStepResultResponse(BaseModel):
    id: int
    run_id: int
    step_node_id: str
    step_type: str
    step_name: str
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    output: dict[str, Any] | None
    error_message: str | None
    error_category: ErrorCategory | None = None
    error_id: str | None = None
    failure: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class WorkflowRunDeviceGroupResponse(BaseModel):
    """Live progress of one fan-out child (see core.models.runs.WorkflowRunDeviceGroup)."""

    child_index: int
    device_names: list[str]
    status: str
    # node_id -> running | success | partial | failed | skipped
    node_states: dict[str, str]
    error_message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None

    model_config = {"from_attributes": True}


class WorkflowRunEventResponse(BaseModel):
    """One live run event (see core.models.runs.WorkflowRunEvent)."""

    id: int
    step_node_id: str
    child_index: int | None = None
    device_name: str | None = None
    level: str
    kind: str
    message: str
    created_at: datetime

    model_config = {"from_attributes": True}


class WorkflowRunEventListResponse(BaseModel):
    events: list[WorkflowRunEventResponse]
    # Pass back as ``after_id`` to fetch only newer events; unchanged when none arrived.
    next_after_id: int


class WorkflowRunSummary(BaseModel):
    id: int
    uuid: str
    workflow_id: int
    triggered_by_id: int | None
    triggered_by_username: str | None
    status: str
    trigger_type: str
    current_node_id: str | None
    debug_message: str | None
    approval_state: dict[str, Any] | None = None
    device_ids: list[str] | None
    run_inputs: dict[str, Any] | None = None
    # The run whose start-workflow step started this one, if any.
    parent_run_id: int | None = None
    # Set on runs the assistant started: the step it may read as the result (see WorkflowRun).
    ai_result_node_id: str | None = None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class WorkflowRunResponse(WorkflowRunSummary):
    hatchet_run_id: str | None
    # Browser link to this run in the Hatchet dashboard; None when it was never dispatched.
    hatchet_dashboard_url: str | None = None
    error_message: str | None
    error_category: ErrorCategory | None = None
    error_id: str | None = None
    step_results: list[WorkflowStepResultResponse] = []
    device_groups: list[WorkflowRunDeviceGroupResponse] = []


class StepProgress(BaseModel):
    """One step's state without its (possibly huge) ``output``."""

    step_node_id: str
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    has_error: bool


class DeviceGroupProgress(BaseModel):
    child_index: int
    status: str
    node_states: dict[str, str]
    started_at: datetime | None = None
    finished_at: datetime | None = None


class RunProgress(BaseModel):
    """What a poller needs to know whether anything changed; no step output (see
    ``GET /runs/{run_id}/progress``). The full run is fetched when it ends or a step is opened."""

    id: int
    status: str
    current_node_id: str | None
    approval_state: dict[str, Any] | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    steps: list[StepProgress]
    device_groups: list[DeviceGroupProgress]


class WorkflowRunListResponse(BaseModel):
    runs: list[WorkflowRunSummary]
    total: int
    limit: int | None = None
    offset: int | None = None

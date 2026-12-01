"""Tools for the run-viewer surface: explain why a run failed, what a step produced.

Pure reads. This is the first surface whose tools can return class B/C data (device names and
attributes, command output, error text, run logs), so every such value goes through the user's
opt-in (``ctx.sharing``) and is replaced by a ``not_shared`` marker when the class is off.
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from services.ai_assistant.data_sharing import (
    DataClass,
    DeviceLabeler,
    SharingPolicy,
    gated,
    mask_run_attributes,
    not_shared_marker,
)
from services.ai_assistant.tools.base import Tool, ToolContext, ToolOutput
from services.ai_assistant.tools.output import cap_strings, no_access
from services.ai_assistant.workflow_expand import build_compact_view

# ``ToolContext.extras`` slot holding the RunViewerState; shared by the run-viewer and Ask the Net.
RUN_VIEWER_KEY = "run_viewer"
MAX_RUNS_LISTED = 20
DEFAULT_RUNS_LISTED = 10
MAX_DEVICES_LISTED = 20
MAX_EVENTS_LISTED = 100
MAX_ARTIFACT_CHARS = 8000
MAX_FIELD_CHARS = 2000
MAX_DISCOVERY_ROWS = 50
TRUNCATION_NOTE = "…[truncated; the output is longer than shown]"


class RunAccessError(Exception):
    """Run missing, or the calling user may not read it (deliberately indistinguishable)."""


class RunReader(Protocol):
    async def get_run(self, run_id: int) -> dict[str, Any]: ...

    async def list_events(
        self, run_id: int, limit: int, node_id: str | None
    ) -> list[dict[str, Any]]: ...

    async def get_artifact(self, run_id: int, artifact_id: str) -> dict[str, Any] | None: ...

    async def get_workflow(self, run_id: int) -> dict[str, Any] | None: ...

    async def list_runs(
        self, workflow_id: int | None, statuses: list[str] | None, limit: int
    ) -> list[dict[str, Any]]: ...


@dataclass(frozen=True)
class RunViewerState:
    run_id: int | None
    reader: RunReader
    sharing: SharingPolicy
    can_list_runs: bool = False  # True where list_runs is in the toolbox (Ask the Net)
    # One labeler per run, seeded from that run's devices only: ``device-N`` then names the same
    # device on every turn, whatever other runs were loaded first (Ask the Net loads several).
    labelers: dict[int, DeviceLabeler] = field(default_factory=dict)
    # Runs already loaded this request (labels are seeded from them; see _load_run).
    loaded: dict[int, dict[str, Any]] = field(default_factory=dict)


def _state(ctx: ToolContext) -> RunViewerState:
    return ctx.extras[RUN_VIEWER_KEY]


def run_viewer_extras(
    reader: RunReader,
    sharing: SharingPolicy,
    run_id: int | None = None,
    *,
    can_list_runs: bool = False,
) -> dict[str, RunViewerState]:
    """The ``ToolContext.extras`` entry the run tools need (one place for both surfaces)."""
    return {
        RUN_VIEWER_KEY: RunViewerState(
            run_id=run_id, reader=reader, sharing=sharing, can_list_runs=can_list_runs
        )
    }


# -- inputs -----------------------------------------------------------------------------------


class RunRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: int | None = Field(
        default=None, description="Run id; omit to use the run open in the UI"
    )


# A closed set: an unknown value ('parse') is an input error, never silently ignored (AT9a-11).
StepInclude = Literal["attributes", "parsed", "discovery"]


class StepResultInput(RunRef):
    node_id: str = Field(min_length=1, max_length=255, description="step_node_id from get_run")
    device: str | None = Field(default=None, max_length=255, description="Only this device")
    include: list[StepInclude] = Field(
        default_factory=list,
        max_length=3,
        description=(
            "Extra detail: 'attributes' (inventory data), 'parsed' (parsed output) and/or "
            "'discovery' (the crawl record of a Discover Network step: visited devices, "
            "neighbours seen but not visited with the reason, link count)"
        ),
    )


class ArtifactInput(RunRef):
    # A UUID, as the REST route parses it: the id reaches a file path, so model text must never
    # pass through unparsed (AT9a-01).
    artifact_id: UUID = Field(description="From get_step_result (a UUID)")


class ListRunsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow_id: int | None = Field(default=None, ge=1, description="Only this workflow's runs")
    status: Literal["pending", "running", "paused", "success", "failed", "cancelled"] | None = (
        Field(default=None, description="Only runs in this status")
    )
    limit: int = Field(default=DEFAULT_RUNS_LISTED, ge=1, le=MAX_RUNS_LISTED)


class EventsInput(RunRef):
    node_id: str | None = Field(default=None, max_length=255)
    limit: int = Field(default=50, ge=1, le=MAX_EVENTS_LISTED)


# -- helpers ----------------------------------------------------------------------------------


def _resolve_run_id(ctx: ToolContext, run_id: int | None) -> int | None:
    resolved = run_id if run_id is not None else _state(ctx).run_id
    if resolved is not None:
        ctx.audit_refs.add(f"run:{resolved}")
    return resolved


_NO_RUN = ToolOutput("No run is open. Ask the user which run (id) to look at.", is_error=True)
# Ask the Net has no open run but offers list_runs; the runs page does not, so it must not be named
# there (the model would call a tool that is not in its toolbox).
_NO_RUN_FIND = ToolOutput(
    "No run is open. Pass a run_id (find one with list_runs) or ask the user which run to look at.",
    is_error=True,
)
_NO_ACCESS = no_access("That run does not exist or you cannot access it.")


def _no_run(ctx: ToolContext) -> ToolOutput:
    return _NO_RUN_FIND if _state(ctx).can_list_runs else _NO_RUN


def _json(value: Any) -> str:
    """Every string leaf bounded (longer than the other families: run errors and parsed values),
    so one huge value cannot flood the context."""
    capped = cap_strings(value, limit=MAX_FIELD_CHARS, marker=f" {TRUNCATION_NOTE}")
    return json.dumps(capped, default=str, indent=1)


def _device_names(run: dict[str, Any]) -> set[str]:
    names: set[str] = set()
    for group in run.get("device_groups", []):
        names.update(group.get("device_names", []))
    for step in run.get("step_results", []):
        for envelope in ((step.get("output") or {}).get("outcomes") or {}).values():
            for device in (envelope.get("devices") or {}).values():
                names.add(device.get("name") or device.get("id") or "unknown")
    return names


async def _load_run(ctx: ToolContext, run_id: int) -> dict[str, Any]:
    """Load a run once per request and seed the device labels from all of its devices in sorted
    order, so ``device-N`` does not depend on which tool the model happened to call first."""
    state = _state(ctx)
    if run_id not in state.loaded:
        run = await state.reader.get_run(run_id)
        labeler = DeviceLabeler(state.sharing)
        labeler.seed(_device_names(run))
        state.labelers[run_id] = labeler
        state.loaded[run_id] = run
    return state.loaded[run_id]


def _device_failures(device: dict[str, Any]) -> list[dict[str, Any]]:
    """Structured failure records of one device (``models.failure``).

    Closed vocabulary and numbers only, so they are metadata and are not gated; the free-text
    ``message`` next to them is class C and stays behind the opt-in.
    """
    return [
        {"step_node_id": e.get("node_id"), **e["failure"]}
        for e in (device.get("errors") or [])
        if isinstance(e, dict) and isinstance(e.get("failure"), dict)
    ]


def _failure_counts(step: dict[str, Any]) -> dict[str, int]:
    """How many devices of a step failed per ``phase/kind`` (one count per device and kind)."""
    counts: Counter[str] = Counter()
    for envelope in ((step.get("output") or {}).get("outcomes") or {}).values():
        for device in (envelope.get("devices") or {}).values():
            kinds = {f"{f.get('phase')}/{f.get('kind')}" for f in _device_failures(device)}
            counts.update(kinds)
    return dict(counts)


def _step_summary(ctx: ToolContext, step: dict[str, Any]) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "node_id": step.get("step_node_id"),
        "step_type": step.get("step_type"),
        "name": step.get("step_name"),
        "status": step.get("status"),
        "started_at": step.get("started_at"),
        "finished_at": step.get("finished_at"),
        "error_category": step.get("error_category"),
        "error_id": step.get("error_id"),
    }
    if isinstance(step.get("failure"), dict):
        summary["failure"] = step["failure"]
    failure_counts = _failure_counts(step)
    if failure_counts:
        summary["device_failures_by_cause"] = failure_counts
    if step.get("error_message"):
        summary["error_message"] = gated(ctx.sharing, DataClass.CONTENT, step["error_message"])
    return summary


def _group_summary(
    ctx: ToolContext, labeler: DeviceLabeler, group: dict[str, Any]
) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "child_index": group["child_index"],
        "status": group["status"],
        "devices": [labeler.label(n) for n in group.get("device_names", [])],
        "node_states": group.get("node_states", {}),
    }
    if group.get("error_message"):
        summary["error_message"] = gated(ctx.sharing, DataClass.CONTENT, group["error_message"])
    return summary


def _device_summary(
    ctx: ToolContext, labeler: DeviceLabeler, device: dict[str, Any], include: set[StepInclude]
) -> dict[str, Any]:
    commands = [
        {
            "command": gated(ctx.sharing, DataClass.CONTENT, c.get("command")),
            "success": c.get("success"),
            "artifact_id": (c.get("output_ref") or {}).get("artifact_id"),
            "summary": gated(ctx.sharing, DataClass.CONTENT, c["summary"])
            if c.get("summary")
            else None,
        }
        for c in (device.get("command_results") or {}).values()
    ]
    out: dict[str, Any] = {
        "device": labeler.label(device.get("name") or device.get("id") or "unknown"),
        "status": device.get("status"),
        "capabilities": device.get("capabilities", []),
        "attribute_groups": sorted((device.get("attribute_bags") or {}).keys()),
        "parsed_keys": sorted((device.get("parsed") or {}).keys()),
        "commands": commands,
        "running_config_artifact": (device.get("running_config_ref") or {}).get("artifact_id"),
        "startup_config_artifact": (device.get("startup_config_ref") or {}).get("artifact_id"),
    }
    failures = _device_failures(device)
    if failures:
        out["failures"] = failures
    if device.get("errors"):
        out["errors"] = gated(ctx.sharing, DataClass.CONTENT, device["errors"])
    if "attributes" in include:
        out["attributes"] = gated(
            ctx.sharing,
            DataClass.INVENTORY,
            ctx.redactor.redact_data(
                mask_run_attributes(ctx.sharing, device.get("attribute_bags"))
            ),
        )
    if "parsed" in include:
        out["parsed"] = gated(
            ctx.sharing, DataClass.CONTENT, ctx.redactor.redact_data(device.get("parsed"))
        )
    return out


# -- Discover Network record ------------------------------------------------------------------

DISCOVERY_SUFFIX = ".discovery"
# The record holds device names, management addresses and text the devices reported about
# themselves: it is shared only when all three switches are on.
_DISCOVERY_CLASSES = (DataClass.INVENTORY, DataClass.ADDRESSES, DataClass.CONTENT)


def _discovery_record(step: dict[str, Any]) -> dict[str, Any] | None:
    """The ``<node id>.discovery`` record the step wrote to its outcome metadata, if any."""
    for envelope in ((step.get("output") or {}).get("outcomes") or {}).values():
        metadata = envelope.get("metadata") if isinstance(envelope, dict) else None
        for key, value in (metadata or {}).items():
            if (
                isinstance(key, str)
                and key.endswith(DISCOVERY_SUFFIX)
                and isinstance(value, dict)
                and isinstance(value.get("visited"), list)
                and isinstance(value.get("seen_not_visited"), list)
            ):
                return value
    return None


def _str_or_none(value: Any) -> str | None:
    return value[:MAX_FIELD_CHARS] if isinstance(value, str) else None


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _rows(value: Any) -> list[dict[str, Any]]:
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _discovery_view(ctx: ToolContext, record: dict[str, Any]) -> dict[str, Any]:
    """A bounded, typed view of the crawl record, or the not-shared marker."""
    for data_class in _DISCOVERY_CLASSES:
        if not ctx.sharing.allows(data_class):
            return not_shared_marker(data_class)
    visited = _rows(record.get("visited"))
    seen = _rows(record.get("seen_not_visited"))
    by_reason: dict[str, int] = {}
    for row in seen:
        reason = _str_or_none(row.get("reason")) or "unknown"
        by_reason[reason] = by_reason.get(reason, 0) + 1
    view: dict[str, Any] = {
        "visited_total": len(visited),
        "visited": [
            {
                "name": _str_or_none(row.get("name")),
                "ip": _str_or_none(row.get("ip")),
                "depth": _int_or_none(row.get("depth")),
                "discovered_from": _str_or_none(row.get("discovered_from")),
                "seed": row.get("seed") is True,
                "cdp_status": _str_or_none(row.get("cdp_status")),
            }
            for row in visited[:MAX_DISCOVERY_ROWS]
        ],
        "seen_not_visited_total": len(seen),
        "seen_by_reason": by_reason,
        "seen_not_visited": [
            {
                "name": _str_or_none(row.get("name")),
                "ip": _str_or_none(row.get("ip")),
                "platform": _str_or_none(row.get("platform")),
                "reason": _str_or_none(row.get("reason")),
                "seen_from": _str_or_none(row.get("seen_from")),
            }
            for row in seen[:MAX_DISCOVERY_ROWS]
        ],
        "links_total": len(_rows(record.get("edges"))),
        "limits_hit": _rows_of_text(record.get("limits_hit")),
        "truncated": record.get("truncated") is True,
    }
    if len(visited) > MAX_DISCOVERY_ROWS or len(seen) > MAX_DISCOVERY_ROWS:
        view["note"] = (
            f"Lists are cut to the first {MAX_DISCOVERY_ROWS} rows; the totals are complete "
            "for the stored record."
        )
    return view


def _rows_of_text(value: Any) -> list[str]:
    return [x for x in value if isinstance(x, str)] if isinstance(value, list) else []


# -- handlers ---------------------------------------------------------------------------------


async def _get_run(ctx: ToolContext, args: RunRef) -> ToolOutput:
    run_id = _resolve_run_id(ctx, args.run_id)
    if run_id is None:
        return _no_run(ctx)
    try:
        run = await _load_run(ctx, run_id)
    except RunAccessError:
        return _NO_ACCESS
    summary: dict[str, Any] = {
        "id": run["id"],
        "workflow_id": run["workflow_id"],
        "status": run["status"],
        "trigger_type": run["trigger_type"],
        "started_at": run.get("started_at"),
        "finished_at": run.get("finished_at"),
        "paused_at_node": run.get("current_node_id"),
        "device_count": len(run.get("device_ids") or []),
        "error_category": run.get("error_category"),
        "error_id": run.get("error_id"),
        "run_inputs": gated(ctx.sharing, DataClass.CONTENT, run.get("run_inputs")),
        "steps": [_step_summary(ctx, s) for s in run.get("step_results", [])],
        "fan_out_groups": [
            _group_summary(ctx, _state(ctx).labelers[run_id], g)
            for g in run.get("device_groups", [])
        ],
    }
    if run.get("error_message"):
        summary["error_message"] = gated(ctx.sharing, DataClass.CONTENT, run["error_message"])
    return ToolOutput(_json(ctx.redactor.redact_data(summary)))


async def _get_step_result(ctx: ToolContext, args: StepResultInput) -> ToolOutput:
    run_id = _resolve_run_id(ctx, args.run_id)
    if run_id is None:
        return _no_run(ctx)
    try:
        run = await _load_run(ctx, run_id)
    except RunAccessError:
        return _NO_ACCESS
    labeler = _state(ctx).labelers[run_id]
    step = next(
        (s for s in run.get("step_results", []) if s.get("step_node_id") == args.node_id), None
    )
    if step is None:
        return ToolOutput(f"No result for step '{args.node_id}' in run {run_id}.", is_error=True)
    include = set(args.include)
    outcomes: dict[str, Any] = {}
    omitted = 0
    for outcome, envelope in ((step.get("output") or {}).get("outcomes") or {}).items():
        devices = [
            d
            for d in (envelope.get("devices") or {}).values()
            if args.device is None
            or labeler.matches(d.get("name") or d.get("id") or "", args.device)
        ]
        omitted += max(0, len(devices) - MAX_DEVICES_LISTED)
        outcomes[outcome] = [
            _device_summary(ctx, labeler, d, include) for d in devices[:MAX_DEVICES_LISTED]
        ]
    # The record goes before the per-device lists: a size cut of the answer drops the tail first.
    result: dict[str, Any] = {"step": _step_summary(ctx, step)}
    if "discovery" in include and (record := _discovery_record(step)) is not None:
        result["discovery"] = _discovery_view(ctx, record)
    result["outcomes"] = outcomes
    if omitted:
        result["note"] = (
            f"{omitted} more device(s) not shown; pass 'device' to look at a specific one."
        )
    return ToolOutput(_json(ctx.redactor.redact_data(result)))


async def read_step_result(
    ctx: ToolContext, run_id: int, node_id: str, include: list[StepInclude]
) -> ToolOutput:
    """``get_step_result`` for another tool (``get_run_result``): same access, gates and limits."""
    return await _get_step_result(
        ctx, StepResultInput(run_id=run_id, node_id=node_id, include=include)
    )


async def _get_artifact(ctx: ToolContext, args: ArtifactInput) -> ToolOutput:
    run_id = _resolve_run_id(ctx, args.run_id)
    if run_id is None:
        return _no_run(ctx)
    if not ctx.sharing.allows(DataClass.CONTENT):
        return ToolOutput(_json(not_shared_marker(DataClass.CONTENT)))
    artifact_id = str(args.artifact_id)
    try:
        artifact = await _state(ctx).reader.get_artifact(run_id, artifact_id)
    except RunAccessError:
        return _NO_ACCESS
    if artifact is None:
        return ToolOutput(f"Artifact '{artifact_id}' not found in run {run_id}.", is_error=True)
    ctx.audit_refs.add(f"artifact:{artifact_id}")
    # Redact before truncating so a secret cut at the boundary cannot dodge the patterns, but
    # only the shown window plus a margin (cut on a line boundary): a multi-megabyte artifact
    # must not cost multi-megabyte regex work, and the work runs off the event loop (S5-13.6).
    raw = str(artifact.get("content") or "")
    window = raw[: MAX_ARTIFACT_CHARS + 4096]
    if len(raw) > len(window) and "\n" in window:
        window = window[: window.rfind("\n")]
    content = await asyncio.to_thread(ctx.redactor.redact, window)
    truncated = len(raw) > MAX_ARTIFACT_CHARS or len(content) > MAX_ARTIFACT_CHARS
    meta = {
        "artifact_id": artifact.get("artifact_id"),
        "kind": artifact.get("kind"),
        "size_bytes": artifact.get("size_bytes"),
        "truncated": truncated,
    }
    body = content[:MAX_ARTIFACT_CHARS] + (f"\n{TRUNCATION_NOTE}" if truncated else "")
    return ToolOutput(f"{json.dumps(meta)}\n<artifact>\n{body}\n</artifact>", truncated=truncated)


async def _list_events(ctx: ToolContext, args: EventsInput) -> ToolOutput:
    run_id = _resolve_run_id(ctx, args.run_id)
    if run_id is None:
        return _no_run(ctx)
    state = _state(ctx)
    try:
        await _load_run(ctx, run_id)  # seeds this run's device labels
        events = await state.reader.list_events(run_id, args.limit, args.node_id)
    except RunAccessError:
        return _NO_ACCESS
    labeler = state.labelers[run_id]
    rows = [
        {
            "step_node_id": e.get("step_node_id"),
            "device": labeler.label(e["device_name"]) if e.get("device_name") else None,
            "level": e.get("level"),
            "kind": e.get("kind"),
            "message": gated(ctx.sharing, DataClass.CONTENT, e.get("message")),
        }
        for e in events
    ]
    if not rows:
        return ToolOutput("No events recorded for this run.")
    return ToolOutput(_json(ctx.redactor.redact_data(rows)))


async def _get_run_workflow(ctx: ToolContext, args: RunRef) -> ToolOutput:
    run_id = _resolve_run_id(ctx, args.run_id)
    if run_id is None:
        return _no_run(ctx)
    try:
        workflow = await _state(ctx).reader.get_workflow(run_id)
    except RunAccessError:
        return _NO_ACCESS
    if workflow is None:
        return ToolOutput("The workflow of this run is not available to you.", is_error=True)
    view = build_compact_view(
        workflow["canvas_nodes"],
        workflow["canvas_edges"],
        workflow["static_attributes"],
        ctx.redactor,
    )
    return ToolOutput(
        _json(
            {
                "note": "Workflow as it is saved NOW; it may have changed since the run.",
                "name": ctx.redactor.redact(str(workflow["name"])),
                **view,
            }
        )
    )


async def _list_runs(ctx: ToolContext, args: ListRunsInput) -> ToolOutput:
    """Newest runs the user may see. Metadata only (ids, status, timings): no gate needed."""
    statuses = [args.status] if args.status else None
    try:
        rows = await _state(ctx).reader.list_runs(args.workflow_id, statuses, args.limit)
    except RunAccessError:
        return _NO_ACCESS
    for row in rows:
        ctx.audit_refs.add(f"run:{row['run_id']}")
    return ToolOutput(_json(ctx.redactor.redact_data({"runs": rows})))


RUN_LOOKUP_TOOLS: tuple[Tool, ...] = (
    Tool(
        "list_runs",
        "Find workflow runs: newest first, optionally for one workflow and/or one status "
        "(e.g. status='failed' for 'what failed last night'). Returns run ids to pass to "
        "get_run. Metadata only.",
        ListRunsInput,
        _list_runs,
    ),
)

RUN_VIEWER_TOOLS: tuple[Tool, ...] = (
    Tool(
        "get_run",
        "Run overview: status, timings, error category, every step with its status (failed steps "
        "show device_failures_by_cause, e.g. 'connect/timeout': 14), and fan-out device groups. "
        "Start here when explaining a failure. Needs no switch; device names need the inventory "
        "switch, error text and run inputs the content switch.",
        RunRef,
        _get_run,
    ),
    Tool(
        "get_step_result",
        "What one step produced, per outcome and device: status, capabilities, commands with "
        "artifact ids, structured failures (phase, kind, attempts, elapsed_ms, hint) and error "
        "text. Pass include=['attributes'] or ['parsed'] for data values. Needs no switch for "
        "statuses and failures; device names and attributes need the inventory switch, error "
        "text, commands and parsed values the content switch.",
        StepResultInput,
        _get_step_result,
    ),
    Tool(
        "get_artifact",
        "Text of a stored artifact (command output, config backup) by artifact id from "
        "get_step_result; long output is truncated. Needs the content switch.",
        ArtifactInput,
        _get_artifact,
    ),
    Tool(
        "list_run_events",
        "The most recent live events of the run (connection attempts, retries, auth failures), "
        "oldest first, optionally for one step. Needs no switch; device names need the inventory "
        "switch, the message text the content switch.",
        EventsInput,
        _list_events,
    ),
    Tool(
        "get_run_workflow",
        "The workflow definition this run belongs to (steps, config, edges), as saved now. "
        "Needs the user's permission to read workflows.",
        RunRef,
        _get_run_workflow,
    ),
)

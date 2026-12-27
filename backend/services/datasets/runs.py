"""The dataset ``runs``: one row per workflow run and inventory device, also for devices the run
did not contain (GENERIC_QUERY.md §66.19).

Pure: the loader turns the stored step results into ``RunSeen``; this module says what a run
tells about a device. "Unknown" is never reported as "was not in the run".
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from math import floor
from typing import Any

from models.reports import Filter
from services.datasets.config_backups import InventoryDevice
from services.datasets.definition import DatasetDef, FieldDef
from services.datasets.query import DatasetError

MAX_ROWS = 5000
# Runs read per query, after the run filters: the newest of every workflow first.
RUN_WINDOW = 20
_SECONDS_PER_DAY = 86400
DONE_STATUSES = frozenset({"success", "failed"})
_OPEN_STEPS = frozenset({"pending", "running"})
MARKER_FIELDS = frozenset({"backup_workflow", "stored_backup_marker"})

RUNS = DatasetDef(
    name="runs",
    label="Workflow runs per device",
    description=(
        f"One row per workflow run and inventory device, also for devices the run did not "
        f"contain: whether the device failed, at which step and why. At most {RUN_WINDOW} "
        "matching runs are read, the newest of every workflow first."
    ),
    base_permissions=frozenset({"workflow_runs:read", "sources.nautobot:read"}),
    base_sharing=frozenset({"inventory"}),
    max_rows=MAX_ROWS,
    fields=(
        FieldDef("device_name", "string", "Inventory name of the device.", "inventory"),
        FieldDef(
            "location",
            "string",
            "Location of the device, as a path. eq / in also match every location below.",
            "inventory",
            hierarchy=True,
        ),
        FieldDef("platform", "string", "Platform of the device in the inventory.", "inventory"),
        FieldDef("run_id", "number", "Number of the run.", "inventory"),
        FieldDef(
            "workflow", "string", "Name of the workflow; names need not be unique.", "inventory"
        ),
        FieldDef("workflow_id", "number", "Number of the workflow.", "inventory"),
        FieldDef("trigger", "string", "manual, scheduled, webhook, workflow, ...", "inventory"),
        FieldDef(
            "run_status",
            "string",
            "Status of the whole run: pending, running, paused, success, failed, cancelled.",
            "inventory",
        ),
        FieldDef(
            "run_error_category",
            "string",
            "configuration, execution or internal, when the run itself failed.",
            "inventory",
        ),
        FieldDef("started", "date", "Day the run started (UTC).", "inventory"),
        FieldDef("age_days", "number", "Whole days since the run started.", "inventory"),
        FieldDef(
            "recency_rank",
            "number",
            "1 = the newest run of its workflow, 2 the one before.",
            "inventory",
        ),
        FieldDef(
            "participation",
            "string",
            "'ok' (no error recorded for the device), 'failed', 'not_in_run' (the run did not "
            "contain it) or 'unknown' (the run is unfinished or its devices cannot be read).",
            "inventory",
        ),
        FieldDef("failed_step", "string", "Name of the step that failed for it.", "inventory"),
        FieldDef("failed_step_type", "string", "Step id of that step.", "inventory"),
        FieldDef(
            "failure_phase", "string", "Where it failed: connect, command, git, ...", "inventory"
        ),
        FieldDef("failure_kind", "string", "Why: timeout, auth_failed, refused, ...", "inventory"),
        FieldDef(
            "failure_hint", "string", "What to check, for example check_credentials.", "inventory"
        ),
        FieldDef("failure_code", "string", "Error code the step recorded.", "content"),
        FieldDef("failure_message", "string", "Error text the step recorded.", "content"),
        FieldDef(
            "error_count", "number", "Errors recorded for the device in the run.", "inventory"
        ),
        FieldDef("last_step", "string", "Last step whose result contains the device.", "inventory"),
        FieldDef(
            "backup_workflow",
            "boolean",
            "Whether the workflow (as it is now) has a 'Store in DB' step that writes a backup "
            "marker of a repository, that is, whether it makes backups.",
            "inventory",
            "git.files:read",
        ),
        FieldDef(
            "stored_backup_marker",
            "boolean",
            "Whether this run stored the backup marker for the device. false covers both 'never "
            "reached the store step' and 'storing failed': participation and failed_step say "
            "which. Empty when the workflow stores none, the run is unfinished or it has no "
            "result of that step.",
            "inventory",
            "git.files:read",
        ),
    ),
)


@dataclass(frozen=True)
class ErrorSeen:
    node_id: str
    occurred_at: str
    code: str | None
    message: str | None
    failure: Mapping[str, Any] | None


@dataclass(frozen=True)
class DeviceSeen:
    name: str
    failed: bool
    errors: tuple[ErrorSeen, ...]
    # Which inventory the device id belongs to ("nautobot", "run_input", ...).
    source: str = ""


@dataclass(frozen=True)
class StepSeen:
    node_id: str
    step_type: str
    name: str
    status: str
    failure: Mapping[str, Any] | None
    error_message: str | None
    # Outcome -> device id -> device; ``None`` when the step stored no readable output.
    outcomes: Mapping[str, Mapping[str, DeviceSeen]] | None


@dataclass(frozen=True)
class RunSeen:
    run_id: int
    workflow_id: int
    workflow: str
    trigger: str
    status: str
    started: datetime | None
    rank: int
    error_category: str | None
    # In the order the step results were created.
    steps: tuple[StepSeen, ...]
    # (source node, outcome, target node) of the workflow's canvas as it is now.
    edges: tuple[tuple[str, str, str], ...]
    # The steps that write a backup marker; ``None`` when no marker key is known.
    marker_nodes: frozenset[str] | None


@dataclass(frozen=True)
class RunScope:
    """Which runs to read; ``None`` does not restrict. Each restriction may keep more runs than
    the filters do (they are applied again to the rows), never fewer."""

    workflows: frozenset[str] | None = None
    run_ids: frozenset[int] | None = None
    backup_workflow: bool | None = None
    workflow_ids: frozenset[int] | None = None
    statuses: frozenset[str] | None = None
    triggers: frozenset[str] | None = None
    ranks: frozenset[int] | None = None
    max_rank: int | None = None
    started_from: date | None = None
    started_to: date | None = None


def _equal_to(filters: Sequence[Filter], field: str) -> frozenset[Any] | None:
    """The values ``eq`` / ``in`` filters on ``field`` allow together."""
    allowed: frozenset[Any] | None = None
    for condition in filters:
        if condition.field != field or condition.op not in ("eq", "in"):
            continue
        found = condition.value if condition.op == "in" else [condition.value]
        wanted = frozenset(v for v in found if isinstance(v, (str, int, float)))
        allowed = wanted if allowed is None else allowed & wanted
    return allowed


def _whole(values: frozenset[Any] | None) -> frozenset[int] | None:
    if values is None:
        return None
    return frozenset(int(v) for v in values if isinstance(v, (int, float)) and v == int(v))


def _bounds(filters: Sequence[Filter]) -> tuple[date | None, date | None]:
    """Inclusive first and last start day the ``started`` filters allow (days are ISO, checked)."""
    low: list[date] = []
    high: list[date] = []
    for condition in filters:
        if condition.field != "started" or condition.op in ("ne", "is_null", "not_null"):
            continue
        found = condition.value if condition.op == "in" else [condition.value]
        days = [date.fromisoformat(v) for v in found if isinstance(v, str)]
        if not days:
            continue
        if condition.op in ("gt", "gte", "eq", "in"):
            low.append(min(days))
        if condition.op in ("lt", "lte", "eq", "in"):
            high.append(max(days))
    return (max(low) if low else None), (min(high) if high else None)


def _highest_rank(filters: Sequence[Filter]) -> int | None:
    found = [
        floor(c.value)
        for c in filters
        if c.field == "recency_rank" and c.op in ("lt", "lte") and isinstance(c.value, (int, float))
    ]
    return min(found) if found else None


def run_scope(filters: Sequence[Filter]) -> RunScope:
    """The run filters that can be applied before the window is cut."""
    backup = _equal_to(filters, "backup_workflow")
    statuses = _equal_to(filters, "run_status")
    triggers = _equal_to(filters, "trigger")
    started_from, started_to = _bounds(filters)
    return RunScope(
        workflows=_equal_to(filters, "workflow"),
        run_ids=_whole(_equal_to(filters, "run_id")),
        backup_workflow=None if backup is None or len(backup) != 1 else bool(next(iter(backup))),
        workflow_ids=_whole(_equal_to(filters, "workflow_id")),
        statuses=statuses,
        triggers=triggers,
        ranks=_whole(_equal_to(filters, "recency_rank")),
        max_rank=_highest_rank(filters),
        started_from=started_from,
        started_to=started_to,
    )


def step_seen(
    *,
    node_id: str,
    step_type: str,
    name: str,
    status: str,
    failure: Mapping[str, Any] | None,
    error_message: str | None,
    output: Mapping[str, Any] | None,
) -> StepSeen:
    """A stored step result reduced to what the rows need, so large outputs are not kept."""
    return StepSeen(node_id, step_type, name, status, failure, error_message, _outcomes(output))


def _outcomes(output: Any) -> dict[str, dict[str, DeviceSeen]] | None:
    stored = output.get("outcomes") if isinstance(output, Mapping) else None
    if not isinstance(stored, Mapping):
        return None
    found: dict[str, dict[str, DeviceSeen]] = {}
    for outcome, envelope in stored.items():
        devices = envelope.get("devices") if isinstance(envelope, Mapping) else None
        if isinstance(devices, Mapping):
            found[outcome] = {
                key: _device(value) for key, value in devices.items() if isinstance(value, Mapping)
            }
    return found or None


def _device(stored: Mapping[str, Any]) -> DeviceSeen:
    errors = tuple(
        ErrorSeen(
            str(e.get("node_id") or ""),
            str(e.get("occurred_at") or ""),
            e.get("code"),
            e.get("message"),
            e["failure"] if isinstance(e.get("failure"), Mapping) else None,
        )
        for e in stored.get("errors") or []
        if isinstance(e, Mapping)
    )
    return DeviceSeen(
        str(stored.get("name") or ""),
        stored.get("status") == "failed",
        errors,
        str(stored.get("source") or ""),
    )


def _devices_of(step: StepSeen) -> dict[str, DeviceSeen]:
    """The devices in any outcome of a step; one with an error wins over its clean copy."""
    merged: dict[str, DeviceSeen] = {}
    for devices in (step.outcomes or {}).values():
        for key, device in devices.items():
            known = merged.get(key)
            if known is None or len(device.errors) > len(known.errors) or device.failed:
                merged[key] = device
    return merged


def _match(
    seen: Mapping[str, DeviceSeen],
    inventory: Sequence[InventoryDevice],
    shared: frozenset[str],
) -> dict[str, str]:
    """``{inventory id: id in the run}``.

    An equal id counts for a Nautobot device or with an equal name: the ids of other sources are
    another namespace. Otherwise a name that is unique on both sides; ``shared`` are names the
    whole inventory has twice, also when ``inventory`` holds only one of them."""
    matched: dict[str, str] = {}
    for device in inventory:
        own = seen.get(device.device_id)
        if own is not None and (own.source == "nautobot" or own.name == device.name):
            matched[device.device_id] = device.device_id
    taken = set(matched.values())
    in_run = Counter(d.name for d in seen.values())
    listed = Counter(d.name for d in inventory)
    by_name = {d.name: key for key, d in seen.items() if in_run[d.name] == 1}
    for device in inventory:
        if device.device_id in matched or listed[device.name] != 1 or device.name in shared:
            continue
        key = by_name.get(device.name)
        if key is not None and key not in taken:
            matched[device.device_id] = key
            taken.add(key)
    return matched


def match_devices(
    run: RunSeen, inventory: Sequence[InventoryDevice], shared: frozenset[str] = frozenset()
) -> tuple[dict[str, str], int]:
    """The matches of one run and how many of its devices are not in ``inventory``."""
    seen: dict[str, DeviceSeen] = {}
    for step in run.steps:
        for key, device in _devices_of(step).items():
            seen.setdefault(key, device)
    matched = _match(seen, inventory, shared)
    return matched, len(set(seen) - set(matched.values()))


@dataclass(frozen=True)
class BuiltRows:
    rows: list[dict[str, Any]]
    # The most devices a run has that are not in the inventory, and whether any was matched by name.
    outside: int
    by_name: bool


def _every_row(_row: Mapping[str, Any]) -> bool:
    return True


def build_rows(
    runs: Sequence[RunSeen],
    devices: Sequence[InventoryDevice],
    *,
    now: datetime,
    keep: Callable[[dict[str, Any]], bool] = _every_row,
    shared: frozenset[str] = frozenset(),
) -> BuiltRows:
    """The rows ``keep`` accepts, runs in the given order. The row cap counts only those."""
    rows: list[dict[str, Any]] = []
    outside, by_name = 0, False
    for run in runs:
        matched, others = match_devices(run, devices, shared)
        outside = max(outside, others)
        by_name = by_name or any(own != seen for own, seen in matched.items())
        per_step = [(step, _devices_of(step)) for step in run.steps]
        known = _selection_known(run)
        for device in devices:
            key = matched.get(device.device_id)
            facts = _absent(run, known) if key is None else _present(run, per_step, key)
            row = _run_columns(run, now) | {
                "device_name": device.name,
                "location": device.location or None,
                "platform": device.platform,
            }
            row |= facts
            if not keep(row):
                continue
            rows.append(row)
            if len(rows) > MAX_ROWS:
                raise DatasetError(
                    f"More than {MAX_ROWS} rows match; filter by device_name, participation, "
                    "recency_rank, workflow or run_id."
                )
    return BuiltRows(rows, outside, by_name)


def _run_columns(run: RunSeen, now: datetime) -> dict[str, Any]:
    age = None
    if run.started is not None:
        age = max(0, int((now - run.started).total_seconds() // _SECONDS_PER_DAY))
    return {
        "run_id": run.run_id,
        "workflow": run.workflow,
        "workflow_id": run.workflow_id,
        "trigger": run.trigger,
        "run_status": run.status,
        "run_error_category": run.error_category,
        "started": run.started.date().isoformat() if run.started else None,
        "age_days": age,
        "recency_rank": run.rank,
        "backup_workflow": None if run.marker_nodes is None else bool(run.marker_nodes),
    }


def _selection_known(run: RunSeen) -> bool:
    """Whether "not in the run" can be said: the run is finished and every step that starts a
    branch worked."""
    targets = {target for _, _, target in run.edges}
    entries = [s for s in run.steps if s.node_id not in targets]
    return (
        run.status in DONE_STATUSES
        and bool(entries)
        and all(s.status in ("success", "partial") for s in entries)
        and any(s.outcomes is not None for s in run.steps)
    )


def _facts(participation: str, marker: bool | None, **facts: Any) -> dict[str, Any]:
    empty = dict.fromkeys(
        (
            "failed_step",
            "failed_step_type",
            "failure_phase",
            "failure_kind",
            "failure_hint",
            "failure_code",
            "failure_message",
            "last_step",
        )
    )
    return (
        empty
        | {"participation": participation, "stored_backup_marker": marker, "error_count": 0}
        | facts
    )


def _marker_ran(run: RunSeen) -> frozenset[str]:
    """The marker steps (of today's canvas) this run has a result for."""
    return (run.marker_nodes or frozenset()) & {step.node_id for step in run.steps}


def _absent(run: RunSeen, known: bool) -> dict[str, Any]:
    marker = False if known and _marker_ran(run) else None
    return _facts("not_in_run" if known else "unknown", marker)


def _present(
    run: RunSeen, per_step: Sequence[tuple[StepSeen, Mapping[str, DeviceSeen]]], key: str
) -> dict[str, Any]:
    mine = [(step, devices[key]) for step, devices in per_step if key in devices]
    if not mine:
        return _absent(run, False)
    errors = sorted(
        {(e.node_id, e.code, e.occurred_at): e for _, d in mine for e in d.errors}.values(),
        key=lambda e: e.occurred_at,
    )
    broken = _broken_step(run, per_step, key)
    facts: dict[str, Any] = {"error_count": len(errors), "last_step": mine[-1][0].name}
    if errors:
        step = next((s for s in run.steps if s.node_id == errors[0].node_id), None)
        facts |= _cause(step, errors[0].failure, errors[0].code, errors[0].message)
    elif broken is not None:
        facts |= _cause(broken, broken.failure, None, broken.error_message)
    failed = bool(errors) or broken is not None or any(d.failed for _, d in mine)
    return _facts(_participation(run, failed), _marker(run, per_step, key), **facts)


def _participation(run: RunSeen, failed: bool) -> str:
    if failed:
        return "failed"
    if run.status == "success":
        return "ok"
    if run.status == "failed" and not any(s.status in _OPEN_STEPS for s in run.steps):
        return "ok"
    return "unknown"


def _broken_step(
    run: RunSeen, per_step: Sequence[tuple[StepSeen, Mapping[str, DeviceSeen]]], key: str
) -> StepSeen | None:
    """A step that failed as a whole although the device entered it."""
    outcomes = {step.node_id: step.outcomes or {} for step, _ in per_step}
    for step, devices in per_step:
        if step.status != "failed" or key in devices:
            continue
        if any(
            key in outcomes.get(source, {}).get(outcome, {})
            for source, outcome, target in run.edges
            if target == step.node_id
        ):
            return step
    return None


def _cause(
    step: StepSeen | None,
    failure: Mapping[str, Any] | None,
    code: str | None,
    message: str | None,
) -> dict[str, Any]:
    failure = failure or {}
    return {
        "failed_step": step.name if step else None,
        "failed_step_type": step.step_type if step else None,
        "failure_phase": failure.get("phase"),
        "failure_kind": failure.get("kind"),
        "failure_hint": failure.get("hint"),
        "failure_code": code,
        "failure_message": message,
    }


def _marker(
    run: RunSeen, per_step: Sequence[tuple[StepSeen, Mapping[str, DeviceSeen]]], key: str
) -> bool | None:
    ran = _marker_ran(run)
    if not ran:
        return None
    for step, _ in per_step:
        if step.node_id not in ran:
            continue
        stored = (step.outcomes or {}).get("success", {}).get(key)
        if stored is not None and not any(e.node_id == step.node_id for e in stored.errors):
            return True
    return False if run.status in DONE_STATUSES else None

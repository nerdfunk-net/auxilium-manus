"""Executor for the assign-nautobot-contact step: contacts and teams of a Nautobot device."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from nautobot_read.client import NautobotError as QueryError
from nautobot_read.queries.contacts import fetch_contact_associations

from core.models.runs import WorkflowRun
from models.workflow_context import DeviceContext, DeviceStatus, StepOutcome, WorkflowContext
from services.artifacts import ArtifactService
from services.nautobot.common.exceptions import NautobotError
from services.nautobot.contacts import ContactKind, NautobotContactsService
from services.nautobot.graphql_client import NautobotServiceClient
from workflow_steps.assign_nautobot_contact.config import get_config
from workflow_steps.common.device_outcomes import build_outcomes
from workflow_steps.common.device_runner import Fail, run_per_device
from workflow_steps.common.failure_records import NOT_FOUND
from workflow_steps.common.nautobot_resolve import resolve_nautobot_device_id
from workflow_steps.common.nautobot_step import (
    NAUTOBOT_CONCURRENCY,
    NautobotBinding,
    bind_nautobot,
)
from workflow_steps.common.run_logging import log_run_id
from workflow_steps.common.step_flags import parse_bool_flag, record_dry_run

if TYPE_CHECKING:
    from services.network.netmiko.session_pool import DeviceSessionPool

logger = logging.getLogger(__name__)

_STEP_ID = "assign-nautobot-contact"
_MODES = ("add", "replace")
_KINDS: tuple[ContactKind, ...] = ("contact", "team")


@dataclass(frozen=True)
class _Assignment:
    kind: ContactKind
    target_id: str
    role_id: str
    status_id: str
    label: str

    @property
    def key(self) -> tuple[str, str, str]:
        """Nautobot's uniqueness: one association per contact or team and role."""
        return (self.kind, self.target_id, self.role_id)


@dataclass(frozen=True)
class _ParsedConfig:
    source_id: str
    replace: bool
    assignments: tuple[_Assignment, ...]
    dry_run: bool


@dataclass(frozen=True)
class _Plan:
    add: list[_Assignment]
    update_status: list[tuple[dict[str, Any], _Assignment]]
    remove: list[dict[str, Any]]


def _uuid(raw: dict[str, Any], key: str, row: int) -> str:
    try:
        return str(uuid.UUID(str(raw.get(key) or "").strip()))
    except ValueError:
        raise ValueError(f"{_STEP_ID}: assignments[{row}].{key} is not selected") from None


def _parse_assignment(raw: Any, row: int) -> _Assignment:
    if not isinstance(raw, dict):
        raise ValueError(f"{_STEP_ID}: assignments[{row}] must be an object")
    kind = str(raw.get("kind") or "").strip().lower()
    if kind not in _KINDS:
        raise ValueError(f"{_STEP_ID}: assignments[{row}].kind must be one of {', '.join(_KINDS)}")
    target_id = _uuid(raw, "id", row)
    return _Assignment(
        kind=kind,
        target_id=target_id,
        role_id=_uuid(raw, "role_id", row),
        status_id=_uuid(raw, "status_id", row),
        label=_label(kind, str(raw.get("name") or target_id), str(raw.get("role_name") or "")),
    )


def _label(kind: str, name: str, role: str) -> str:
    return f"{kind} {name} ({role})" if role else f"{kind} {name}"


def _parse_config(config: dict[str, Any]) -> _ParsedConfig:
    source_id = str(config.get("nautobot_source_id") or "").strip()
    if not source_id:
        raise ValueError(f"{_STEP_ID}: nautobot_source_id is not configured")
    mode = str(config.get("mode") or get_config()["mode"]).strip().lower()
    if mode not in _MODES:
        raise ValueError(f"{_STEP_ID}: mode must be one of {', '.join(_MODES)}")
    rows = config.get("assignments") or []
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{_STEP_ID}: configure at least one contact or team")
    assignments = tuple(_parse_assignment(raw, row) for row, raw in enumerate(rows))
    if len({a.key for a in assignments}) != len(assignments):
        raise ValueError(f"{_STEP_ID}: the same contact or team is listed twice with one role")
    return _ParsedConfig(
        source_id=source_id,
        replace=mode == "replace",
        assignments=assignments,
        dry_run=parse_bool_flag(config, "dry_run", default=False),
    )


def _plan(existing: list[dict[str, Any]], parsed: _ParsedConfig) -> _Plan:
    current = {(row["kind"], row["id"], row["role"]["id"]): row for row in existing}
    wanted = {a.key for a in parsed.assignments}
    add = [a for a in parsed.assignments if a.key not in current]
    if not parsed.replace:
        return _Plan(add=add, update_status=[], remove=[])
    return _Plan(
        add=add,
        update_status=[
            (current[a.key], a)
            for a in parsed.assignments
            if a.key in current and current[a.key]["status"]["id"] != a.status_id
        ],
        remove=[row for key, row in current.items() if key not in wanted],
    )


async def _apply(contacts: NautobotContactsService, device_id: str, plan: _Plan) -> None:
    # Removal comes last: a failure before it leaves the device with what it had, plus more.
    for item in plan.add:
        await contacts.create_association(
            device_id=device_id,
            kind=item.kind,
            target_id=item.target_id,
            role_id=item.role_id,
            status_id=item.status_id,
        )
    for row, item in plan.update_status:
        await contacts.set_association_status(row["association_id"], item.status_id)
    for row in plan.remove:
        await contacts.delete_association(row["association_id"])


def _preview(plan: _Plan) -> dict[str, list[str]]:
    return {
        "would_add": [item.label for item in plan.add],
        "would_update_status": [item.label for _row, item in plan.update_status],
        "would_remove": [
            _label(row["kind"], row["name"], row["role"]["name"]) for row in plan.remove
        ],
    }


async def _assign_one(
    device: DeviceContext, *, binding: NautobotBinding, parsed: _ParsedConfig, node_id: str
) -> DeviceContext | Fail:
    device_id = await resolve_nautobot_device_id(
        nautobot_service=binding.service, credentials=binding.credentials, device=device
    )
    if device_id is None:
        return Fail(
            "not_found",
            f"No Nautobot device found for workflow device {device.id} "
            f"(name={device.name!r}, ip={device.primary_ip4!r})",
            failure=NOT_FOUND,
        )
    reader = NautobotServiceClient(binding.service, binding.credentials)
    plan = _plan(await fetch_contact_associations(reader, device_id), parsed)
    if parsed.dry_run:
        return record_dry_run(device, node_id=node_id, payload=_preview(plan))
    await _apply(NautobotContactsService(binding.client), device_id, plan)
    return device.model_copy(update={"status": DeviceStatus.OK})


async def execute(
    *,
    config: dict[str, Any],
    context: WorkflowContext,
    run: WorkflowRun,
    artifact_service: ArtifactService,
    node_id: str,
    device_sessions: DeviceSessionPool,
) -> list[StepOutcome]:
    del artifact_service, device_sessions

    parsed = _parse_config(config)
    if not context.devices:
        return [StepOutcome(name="success", context=context)]

    binding = bind_nautobot(run, parsed.source_id, step_id=_STEP_ID)
    logger.info(
        "%s started run_id=%s source_id=%s devices=%d assignments=%d replace=%s dry_run=%s",
        _STEP_ID,
        log_run_id(run),
        parsed.source_id,
        len(context.devices),
        len(parsed.assignments),
        parsed.replace,
        parsed.dry_run,
    )

    async def work(_device_id: str, device: DeviceContext) -> DeviceContext | Fail:
        return await _assign_one(
            device, binding=binding, parsed=parsed, node_id=node_id
        )

    batch = await run_per_device(
        context,
        work,
        node_id=node_id,
        step_id=_STEP_ID,
        concurrency=NAUTOBOT_CONCURRENCY,
        keep_text=(NautobotError, QueryError),
    )
    logger.info(
        "%s finished success=%d failure=%d run_id=%s",
        _STEP_ID,
        len(batch.ok),
        len(batch.failed),
        log_run_id(run),
    )
    return build_outcomes(context, batch.ok, batch.failed)

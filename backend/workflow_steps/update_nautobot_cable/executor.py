"""Executor for the update-nautobot-cable step.

Turns the parsed CDP neighbour table of each device into Nautobot cables. The plan is made once
for all devices of the run (``planner.py``), so a link both ends report is one cable and no
cable is deleted before the whole run has been read.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from core.models.runs import WorkflowRun
from models.workflow_context import DeviceContext, DeviceError, StepOutcome, WorkflowContext
from services.artifacts import ArtifactService
from services.nautobot.devices.common import DeviceCommonService
from services.nautobot.managers.cable_manager import CableManager
from services.workflow_context.node_result import set_node_result
from workflow_steps.common.device_outcomes import (
    build_outcomes,
    fail_device_with_error,
    mark_device_failed,
)
from workflow_steps.common.failure_records import NOT_FOUND
from workflow_steps.common.nautobot_resolve import resolve_nautobot_device_id
from workflow_steps.common.nautobot_step import bind_nautobot
from workflow_steps.common.partial_outcomes import NAUTOBOT_TEXT, device_error_from_exception
from workflow_steps.common.run_logging import log_run_id
from workflow_steps.common.step_flags import parse_bool_flag, record_dry_run, require_text
from workflow_steps.update_nautobot_cable.apply import Applied, apply_plan, preview
from workflow_steps.update_nautobot_cable.config import get_config
from workflow_steps.update_nautobot_cable.inventory import CableInventory
from workflow_steps.update_nautobot_cable.observe import (
    Observation,
    neighbor_rows,
    observe_device,
)
from workflow_steps.update_nautobot_cable.planner import (
    MODES,
    SYNC_SCOPES,
    CablePlan,
    plan_cables,
)
from workflow_steps.update_nautobot_cable.report import device_failures, device_report, totals

if TYPE_CHECKING:
    from services.network.netmiko.session_pool import DeviceSessionPool

logger = logging.getLogger(__name__)

_STEP_ID = "update-nautobot-cable"


@dataclass(frozen=True)
class _ParsedConfig:
    source_id: str
    neighbors_path: str
    mode: str
    sync_scope: str
    cable_status: str
    dry_run: bool


@dataclass
class _Collected:
    observations: dict[str, Observation]
    failed: dict[str, DeviceContext]
    owner_of: dict[str, str]
    # Ports of devices whose table could not be used: nothing on them is deleted.
    protected: set[str]
    # A device could not be read at all, so which cables are its own is unknown: no stale deletes.
    blind: bool = False


def _choice(config: dict[str, Any], key: str, allowed: tuple[str, ...]) -> str:
    value = str(config.get(key) or get_config()[key]).strip()
    if value not in allowed:
        raise ValueError(f"{_STEP_ID}: {key} must be one of {', '.join(allowed)}")
    return value


def _parse_config(config: dict[str, Any]) -> _ParsedConfig:
    defaults = get_config()
    return _ParsedConfig(
        source_id=require_text(config, "nautobot_source_id", step_id=_STEP_ID),
        neighbors_path=require_text(config, "neighbors_path", step_id=_STEP_ID),
        mode=_choice(config, "mode", MODES),
        sync_scope=_choice(config, "sync_scope", SYNC_SCOPES),
        cable_status=require_text(
            config, "cable_status", step_id=_STEP_ID, default=defaults["cable_status"]
        ),
        dry_run=parse_bool_flag(config, "dry_run", default=defaults["dry_run"]),
    )


async def _collect_one(
    *,
    key: str,
    device: DeviceContext,
    parsed: _ParsedConfig,
    inventory: CableInventory,
    node_id: str,
    collected: _Collected,
) -> None:
    was_blind, collected.blind = collected.blind, True  # until this device's ports are known
    device_id = await resolve_nautobot_device_id(
        nautobot_service=inventory.nautobot, credentials=inventory.credentials, device=device
    )
    if device_id is None:
        collected.blind = was_blind
        collected.failed[key] = mark_device_failed(
            device,
            node_id=node_id,
            step_id=_STEP_ID,
            code="not_found",
            message=f"No Nautobot device found for {device.name!r}",
            failure=NOT_FOUND,
        )
        return
    ports = await inventory.ports(device_id, device.name or device_id)
    collected.blind = was_blind
    collected.owner_of.update({port.id: device_id for port in ports.values()})
    try:
        collected.observations[key] = await observe_device(
            device_id=device_id,
            device_name=device.name or device_id,
            rows=neighbor_rows(device, parsed.neighbors_path),
            inventory=inventory,
        )
    except Exception:
        collected.protected.update(port.id for port in ports.values())
        raise


async def _collect(
    context: WorkflowContext, parsed: _ParsedConfig, inventory: CableInventory, node_id: str
) -> _Collected:
    collected = _Collected({}, {}, {}, set())
    for key, device in context.devices.items():
        try:
            await _collect_one(
                key=key,
                device=device,
                parsed=parsed,
                inventory=inventory,
                node_id=node_id,
                collected=collected,
            )
        except Exception as exc:
            error = device_error_from_exception(
                exc, node_id=node_id, step_id=_STEP_ID, keep_text=NAUTOBOT_TEXT
            )
            collected.failed[key] = fail_device_with_error(device, error)
    return collected


def _plan(collected: _Collected, parsed: _ParsedConfig, inventory: CableInventory) -> CablePlan:
    observations = collected.observations.values()
    incomplete = (o.own_ports for o in observations if not o.complete)
    protected = collected.protected.union(*incomplete)
    sync_ports: set[str] = set().union(*(o.own_ports for o in observations if o.complete))
    return plan_cables(
        links=[link for o in observations for link in o.links],
        cables=list(inventory.cables.values()),
        mode=parsed.mode,
        sync_scope=parsed.sync_scope,
        reported_ports=protected.union(*(o.reported for o in observations)),
        sync_ports=set() if collected.blind else sync_ports - protected,
    )


def _finish_device(
    *,
    device: DeviceContext,
    observation: Observation,
    applied: Applied,
    inventory: CableInventory,
    node_id: str,
    dry_run: bool,
) -> tuple[DeviceContext, bool]:
    report = device_report(observation, applied, inventory)
    if dry_run:
        updated = record_dry_run(device, node_id=node_id, payload=report)
    else:
        parsed = set_node_result(device.parsed, node_id, "cables", report)
        updated = device.model_copy(update={"parsed": parsed})
    errors = _device_errors(observation, applied, node_id)
    if not errors:
        return updated, True
    for error in errors:
        logger.warning("%s failed device=%s %s", _STEP_ID, device.name, error.message)
        updated = fail_device_with_error(updated, error)
    return updated, False


def _device_errors(observation: Observation, applied: Applied, node_id: str) -> list[DeviceError]:
    errors = []
    if observation.missing:
        message = f"Interface not found in Nautobot: {', '.join(observation.missing)}"
        errors.append(("interface_not_found", message, NOT_FOUND))
    if failures := device_failures(observation, applied):
        errors.append(("cable_write_failed", "; ".join(failures), None))
    return [
        DeviceError(node_id=node_id, step_id=_STEP_ID, code=code, message=message, failure=failure)
        for code, message, failure in errors
    ]


def _outcomes(
    context: WorkflowContext,
    collected: _Collected,
    applied: Applied,
    inventory: CableInventory,
    node_id: str,
    dry_run: bool,
) -> list[StepOutcome]:
    succeeded: dict[str, DeviceContext] = {}
    failed = dict(collected.failed)
    for key, observation in collected.observations.items():
        device, ok = _finish_device(
            device=context.devices[key],
            observation=observation,
            applied=applied,
            inventory=inventory,
            node_id=node_id,
            dry_run=dry_run,
        )
        (succeeded if ok else failed)[key] = device
    counts = {**totals(applied, collected.observations.values()), "dry_run": dry_run}
    metadata = {f"{node_id}.update_cable_counts": counts}
    return build_outcomes(context, succeeded, failed, metadata=metadata)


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
    inventory = CableInventory(binding.service, binding.credentials, CableManager(binding.client))
    status_id = await DeviceCommonService(binding.client).resolve_status_id(
        parsed.cable_status, "dcim.cable"
    )
    logger.info(
        "%s started run_id=%s devices=%d mode=%s dry_run=%s",
        _STEP_ID,
        log_run_id(run),
        len(context.devices),
        parsed.mode,
        parsed.dry_run,
    )
    collected = await _collect(context, parsed, inventory, node_id)
    plan = _plan(collected, parsed, inventory)
    applied = (
        preview(plan)
        if parsed.dry_run
        else await apply_plan(
            plan, status_id=status_id, inventory=inventory, owner_of=collected.owner_of
        )
    )
    logger.info(
        "%s finished run_id=%s %s",
        _STEP_ID,
        log_run_id(run),
        totals(applied, collected.observations.values()),
    )
    return _outcomes(context, collected, applied, inventory, node_id, parsed.dry_run)

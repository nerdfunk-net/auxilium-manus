"""Executor for the get-nautobot-devices step."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import service_factory
from core.models.runs import WorkflowRun
from models.sources_nautobot import DeviceInfo, LogicalCondition, LogicalOperation
from models.workflow_context import StepOutcome, WorkflowContext
from services.artifacts import ArtifactService
from services.workflow.device_filter import filter_has_condition
from services.workflow.saved_inventory import acting_username
from workflow_steps.common.device_builders import device_context_from_nautobot
from workflow_steps.common.fan_out import inventory_metadata
from workflow_steps.common.nautobot_source import resolve_nautobot_credentials
from workflow_steps.common.run_logging import log_run_id
from workflow_steps.common.run_param_reference import resolve_config_reference
from workflow_steps.common.run_session import require_session
from workflow_steps.common.step_flags import parse_int_flag
from workflow_steps.get_nautobot_devices.config import get_config

if TYPE_CHECKING:
    from services.network.netmiko.session_pool import DeviceSessionPool

logger = logging.getLogger(__name__)
_STEP_ID = "get-nautobot-devices"


def _filter_tree_to_operations(tree: dict[str, Any]) -> list[LogicalOperation]:
    """Convert a stored FilterTree dict to LogicalOperation list."""
    if not tree or not tree.get("items"):
        return []

    def group_to_op(group: dict[str, Any]) -> LogicalOperation:
        conditions: list[LogicalCondition] = []
        nested: list[LogicalOperation] = []
        for item in group.get("items", []):
            if "items" in item:
                op = group_to_op(item)
                if item.get("negate"):
                    nested.append(
                        LogicalOperation(
                            operation_type="NOT",
                            conditions=[],
                            nested_operations=[op],
                        )
                    )
                else:
                    nested.append(op)
            else:
                conditions.append(
                    LogicalCondition(
                        field=item.get("field", ""),
                        operator=item.get("operator", ""),
                        value=item.get("value", ""),
                    )
                )
        return LogicalOperation(
            operation_type=group.get("logic", "AND"),
            conditions=conditions,
            nested_operations=nested,
        )

    op = group_to_op(tree)
    if tree.get("negate"):
        return [LogicalOperation(operation_type="NOT", conditions=[], nested_operations=[op])]
    return [op]


def _parse_window(config: dict[str, Any]) -> tuple[int | None, int]:
    """Read the optional ``limit`` / ``offset``; blank or missing means "all devices"."""
    raw_limit = config.get("limit")
    limit = (
        None
        if raw_limit is None or (isinstance(raw_limit, str) and not raw_limit.strip())
        else parse_int_flag(config, "limit", default=1, minimum=1, step_id=_STEP_ID)
    )
    offset = parse_int_flag(config, "offset", default=0, minimum=0, step_id=_STEP_ID)
    return limit, offset


def _apply_window(devices: list[DeviceInfo], limit: int | None, offset: int) -> list[DeviceInfo]:
    """Return the ``[offset, offset + limit)`` slice of *devices* sorted by name.

    The resolved list has no stable order (a filter is evaluated as sets), so a subset is
    only reproducible after sorting. Without a window the list is returned untouched.
    """
    if limit is None and offset == 0:
        return devices
    ordered = sorted(devices, key=lambda device: (device.name or "", device.id))
    end = None if limit is None else offset + limit
    return ordered[offset:end]


def _summary(selected: int, total: int, limit: int | None, offset: int) -> str:
    if limit is None and offset == 0:
        return f"found {selected} device(s)"
    limit_text = "none" if limit is None else str(limit)
    return f"found {selected} of {total} device(s) (offset {offset}, limit {limit_text})"


async def _resolve_saved_inventory(
    source_service: Any,
    *,
    db: Any,
    run: WorkflowRun,
    config: dict[str, Any],
    reference: str,
    from_run_param: bool,
    source_id: str,
) -> list[DeviceInfo]:
    """Resolve a saved inventory to devices, RBAC-scoped to the triggering user."""
    origin = "run parameter" if from_run_param else "selected inventory"
    try:
        inventory_id = int(reference)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"get-nautobot-devices: {origin} did not resolve to an inventory id (got {reference!r})"
        ) from exc

    # ``None`` for a run without a triggering user: global inventories only (W10-04).
    username = acting_username(db, run.triggered_by_id)
    logger.info(
        "get-nautobot-devices run_id=%s source_id=%s inventory_source=%s "
        "inventory_id=%s acting_user=%s",
        log_run_id(run),
        source_id,
        "run_param" if from_run_param else "fixed",
        inventory_id,
        username,
    )
    try:
        return await source_service.resolve_saved_inventory_devices_by_id(inventory_id, username)
    except PermissionError as exc:
        raise ValueError(
            f"get-nautobot-devices: inventory {inventory_id} is not accessible to the "
            f"user that triggered this run"
        ) from exc
    except ValueError as exc:
        # Deleted / inactive / unreadable. Fail loudly: silently falling back to
        # the step's old copy would run against devices nobody chose any more.
        name = str(config.get("inventory_name") or "").strip()
        label = f"{inventory_id} ({name!r})" if name and not from_run_param else str(inventory_id)
        hint = "" if from_run_param else " Select an inventory again in the step."
        raise ValueError(
            f"get-nautobot-devices: saved inventory {label} cannot be used: {exc}.{hint}"
        ) from exc


async def execute(
    *,
    config: dict[str, Any],
    context: WorkflowContext,
    run: WorkflowRun,
    artifact_service: ArtifactService,
    node_id: str,
    device_sessions: DeviceSessionPool,
) -> list[StepOutcome]:
    del artifact_service  # unused for this step

    source_id = config.get("nautobot_source_id", "").strip()
    device_filter = config.get("device_filter", {})
    inventory_type = config.get("inventory_type", get_config()["inventory_type"])
    device_ids = config.get("device_ids") or []

    if not source_id:
        raise ValueError("get-nautobot-devices: nautobot_source_id is not configured")
    limit, offset = _parse_window(config)

    db = require_session(run, _STEP_ID)

    credentials = resolve_nautobot_credentials(db, source_id, step_id=_STEP_ID)
    source_service = service_factory.build_nautobot_source_service(credentials, db)

    from_run_param = (
        str(config.get("inventory_source") or get_config()["inventory_source"]).strip()
        == "run_param"
    )
    # The inventory id comes either from a run parameter or from the id selected in
    # the workflow builder (`inventory_id`); the helper raises if a run parameter
    # is selected but unset, instead of falling back to a stale literal.
    inventory_reference = resolve_config_reference(
        config,
        source_key="inventory_source",
        param_key="inventory_param",
        literal_key="inventory_id",
        run_inputs=run.run_inputs,
    )

    if from_run_param or inventory_reference:
        # A saved inventory is always resolved live — through this one path for both
        # ways of naming it — so editing the inventory changes what the next run
        # targets. The step's own device_filter / device_ids copy is not consulted.
        devices = await _resolve_saved_inventory(
            source_service,
            db=db,
            run=run,
            config=config,
            reference=inventory_reference,
            from_run_param=from_run_param,
            source_id=source_id,
        )
    elif inventory_type == "static":
        logger.info(
            "get-nautobot-devices run_id=%s source_id=%s inventory_type=static device_ids=%d",
            log_run_id(run),
            source_id,
            len(device_ids),
        )
        devices = await source_service.resolve_devices_by_ids(device_ids)
    else:
        # Ad-hoc selection with no saved inventory (imported / AI-written workflows):
        # the filter stored in the step is the definition.
        if not filter_has_condition(device_filter):
            # An empty filter evaluates to every device in Nautobot. A step that selects
            # "nothing" by accident must never turn into "the whole network" for the steps
            # behind it, so refuse; an intentional all-devices run uses the all_devices field.
            raise ValueError(
                "get-nautobot-devices: no inventory is selected and the device filter has no "
                "condition, which would select every device in Nautobot. Select an inventory "
                "or add a filter condition (use the all_devices field to select all devices "
                "on purpose)."
            )
        operations = _filter_tree_to_operations(device_filter)
        logger.info(
            "get-nautobot-devices run_id=%s source_id=%s inventory_type=filter operations=%d",
            log_run_id(run),
            source_id,
            len(operations),
        )
        # strict: a failed condition must fail the step, not select a different device set
        devices, _ = await source_service.preview_inventory(operations, strict=True)

    total = len(devices)
    devices = _apply_window(devices, limit, offset)
    logger.info(
        "get-nautobot-devices returning %d of %d devices (offset=%s limit=%s) run_id=%s",
        len(devices),
        total,
        offset,
        limit,
        log_run_id(run),
    )

    new_devices = {
        device.id: device_context_from_nautobot(device, source_id=source_id) for device in devices
    }
    metadata = inventory_metadata(
        context.metadata,
        node_id,
        config.get("fan_out"),
        source_id=source_id,
        total=len(new_devices),
    )

    new_context = context.model_copy(
        update={
            "devices": {**context.devices, **new_devices},
            "metadata": metadata.success,
        }
    )
    return [
        StepOutcome(
            name="success",
            context=new_context,
            summary=_summary(len(new_devices), total, limit, offset),
        )
    ]

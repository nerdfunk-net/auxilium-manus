"""Executor for the set-default-attributes step."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

from core.models.runs import WorkflowRun
from models.workflow_context import Capability, DeviceContext, StepOutcome, WorkflowContext
from services.artifacts import ArtifactService
from workflow_steps.common.attribute_defaults import (
    NAMED_REFERENCE_KEYS,
    SCALAR_KEYS,
    merge_nautobot_defaults,
    normalize_defaults_block,
)
from workflow_steps.common.git_repository_loader import parse_repository_id
from workflow_steps.common.run_logging import log_run_id
from workflow_steps.common.step_flags import parse_bool_flag
from workflow_steps.set_default_attributes.config import get_config
from workflow_steps.set_default_attributes.git_source import load_yaml_from_git_source
from workflow_steps.set_default_attributes.run_answers import (
    apply_run_answers,
    split_run_answers,
)

if TYPE_CHECKING:
    from services.network.netmiko.session_pool import DeviceSessionPool

logger = logging.getLogger(__name__)

_STEP_ID = "set-default-attributes"


def _enabled_value(spec: Any) -> Any:
    """The value of a ticked field with its type kept; ``None`` when unticked or empty.

    ``normalize_defaults_block`` decides what each field makes of the type.
    """
    if not isinstance(spec, dict) or not spec.get("enabled"):
        return None
    value = spec.get("value")
    if isinstance(value, str):
        return value.strip() or None
    return None if value in ([], {}) else value


def _defaults_from_manual_config(attributes: dict[str, Any]) -> dict[str, Any]:
    raw: dict[str, Any] = {}

    for key in (*NAMED_REFERENCE_KEYS, *SCALAR_KEYS, "tags"):
        value = _enabled_value(attributes.get(key))
        if value is not None:
            raw[key] = value

    device_type_spec = attributes.get("device_type")
    if isinstance(device_type_spec, dict) and device_type_spec.get("enabled"):
        model = str(device_type_spec.get("model") or "").strip()
        manufacturer = str(device_type_spec.get("manufacturer") or "").strip()
        if model or manufacturer:
            raw["device_type"] = {
                "model": model,
                "manufacturer": {"name": manufacturer} if manufacturer else {},
            }

    custom_fields_spec = attributes.get("custom_fields")
    if isinstance(custom_fields_spec, dict):
        custom_fields = {
            name: _enabled_value(spec)
            for name, spec in custom_fields_spec.items()
            if _enabled_value(spec) is not None
        }
        if custom_fields:
            raw["custom_fields"] = custom_fields

    interfaces_spec = attributes.get("interfaces")
    if isinstance(interfaces_spec, list):
        raw["interfaces"] = interfaces_spec

    return raw


def _mapping(config: dict[str, Any], key: str) -> dict[str, Any]:
    value = config.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{_STEP_ID}: {key} must be a mapping")
    return value


def _defaults_from_git(config: dict[str, Any]) -> dict[str, Any]:
    git_config = _mapping(config, "git")
    raw_repository_id = git_config.get("git_repository_id")
    git_repository_id = parse_repository_id(raw_repository_id, step_id=_STEP_ID)
    filename_pattern = str(git_config.get("filename_pattern") or "").strip()

    parsed = load_yaml_from_git_source(
        git_repository_id=git_repository_id,
        filename_pattern=filename_pattern,
        step_id=_STEP_ID,
        directory=str(git_config.get("directory") or "").strip(),
    )
    devices_block = parsed.get("devices") if isinstance(parsed, dict) else None
    if not isinstance(devices_block, dict):
        raise ValueError(f"{_STEP_ID}: YAML file must contain a top-level 'devices' mapping")
    return devices_block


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

    overwrite = parse_bool_flag(config, "overwrite", default=False)
    mode = str(config.get("mode") or get_config()["mode"]).strip().lower()

    raw_answers: dict[str, Any] = {}
    if mode == "manual":
        attributes = _mapping(config, "attributes")
        raw_defaults, raw_answers = split_run_answers(
            attributes=attributes,
            run_inputs=run.run_inputs,
            node_id=node_id,
            saved=_defaults_from_manual_config(attributes),
        )
    elif mode == "git":
        raw_defaults = await asyncio.get_running_loop().run_in_executor(
            None, lambda: _defaults_from_git(config)
        )
    else:
        raise ValueError(f"{_STEP_ID}: mode must be 'manual' or 'git', got {mode!r}")

    defaults = normalize_defaults_block(raw_defaults)
    answers = normalize_defaults_block(raw_answers)

    logger.info(
        "%s started run_id=%s node_id=%s mode=%s overwrite=%s devices=%d",
        _STEP_ID,
        log_run_id(run),
        node_id,
        mode,
        overwrite,
        len(context.devices),
    )

    if not context.devices or not (defaults or answers):
        logger.info("%s finished (no-op) run_id=%s", _STEP_ID, log_run_id(run))
        return [StepOutcome(name="success", context=context)]

    updated_devices: dict[str, DeviceContext] = {}
    for device_id, device in context.devices.items():
        existing_bag = device.attribute_bags.get("nautobot")
        merged_bag = merge_nautobot_defaults(existing_bag, defaults, overwrite=overwrite)
        merged_bag = apply_run_answers(merged_bag, answers)
        updated_devices[device_id] = device.model_copy(
            update={
                "attribute_bags": {**device.attribute_bags, "nautobot": merged_bag},
                "capabilities": device.capabilities | {Capability.ATTRIBUTES},
            }
        )

    logger.info(
        "%s finished run_id=%s devices_updated=%d",
        _STEP_ID,
        log_run_id(run),
        len(updated_devices),
    )

    new_context = context.model_copy(update={"devices": updated_devices})
    return [StepOutcome(name="success", context=new_context)]

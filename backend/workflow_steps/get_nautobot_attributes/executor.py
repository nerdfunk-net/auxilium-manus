"""Executor for the get-nautobot-attributes step."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from nautobot_read.client import NautobotError as QueryError

import service_factory
from core.models.runs import WorkflowRun
from models.workflow_context import (
    Capability,
    DeviceContext,
    DeviceStatus,
    StepOutcome,
    WorkflowContext,
)
from services.artifacts import ArtifactService
from services.nautobot.client import NautobotService
from services.nautobot.common.exceptions import NautobotError
from services.nautobot.credentials import NautobotCredentials
from services.nautobot.devices.attribute_bag import (
    CONTACTS_GROUP,
    attributes_from_detail,
    build_attribute_variables,
    device_query_for_groups,
    normalize_attribute_groups,
    with_contacts,
)
from services.nautobot.devices.cable_normalize import normalize_cables as normalize_cables_in_bag
from workflow_steps.common.device_outcomes import build_outcomes
from workflow_steps.common.device_runner import Fail, run_per_device
from workflow_steps.common.failure_records import NOT_FOUND
from workflow_steps.common.nautobot_resolve import resolve_nautobot_device_id
from workflow_steps.common.nautobot_source import resolve_nautobot_credentials
from workflow_steps.common.nautobot_step import NAUTOBOT_CONCURRENCY
from workflow_steps.common.run_logging import log_run_id
from workflow_steps.common.run_session import require_session
from workflow_steps.common.step_flags import parse_bool_flag

if TYPE_CHECKING:
    from services.network.netmiko.session_pool import DeviceSessionPool

logger = logging.getLogger(__name__)

_STEP_ID = "get-nautobot-attributes"


@dataclass(frozen=True)
class _ParsedConfig:
    source_id: str
    list_of_attributes: list[str]
    case_insensitive_lookup: bool
    normalize_cables: bool


async def _fetch_device(
    nautobot_service: NautobotService,
    credentials: NautobotCredentials,
    device_id: str,
    variables: dict[str, Any],
    query: str,
) -> dict[str, Any] | None:
    vars_with_id = {"deviceId": device_id, **variables}
    # strict: an `errors` answer (permission, schema) is a failure with its cause, not "no data".
    response = await nautobot_service.graphql_query(
        query, vars_with_id, credentials, strict=True
    )
    device = (response.get("data") or {}).get("device")
    if device is None:
        logger.warning(
            "get-nautobot-attributes: no device data for id=%s errors=%s",
            device_id,
            response.get("errors"),
        )
    return device


def _parse_config(config: dict[str, Any]) -> _ParsedConfig:
    source_id = str(config.get("nautobot_source_id") or "").strip()
    if not source_id:
        raise ValueError("get-nautobot-attributes: nautobot_source_id is not configured")
    list_of_attributes: list[str] = config.get("list_of_attributes") or []
    case_insensitive_lookup = parse_bool_flag(config, "case_insensitive_lookup", default=False)
    normalize_cables = parse_bool_flag(config, "normalize_cables", default=True)
    return _ParsedConfig(
        source_id=source_id,
        list_of_attributes=list_of_attributes,
        case_insensitive_lookup=case_insensitive_lookup,
        normalize_cables=normalize_cables,
    )


def _bind_nautobot(
    run: WorkflowRun, source_id: str
) -> tuple[NautobotCredentials, NautobotService]:
    db = require_session(run, _STEP_ID)

    credentials = resolve_nautobot_credentials(
        db, source_id, step_id=_STEP_ID
    )
    nautobot_service = service_factory.get_nautobot_app_service()
    return credentials, nautobot_service


async def _nautobot_bag(
    detail: dict[str, Any],
    *,
    nautobot_service: NautobotService,
    credentials: NautobotCredentials,
    device_id: str,
    normalize_cables: bool,
    include_contacts: bool,
) -> dict[str, Any]:
    bag = attributes_from_detail(detail)
    if normalize_cables:
        bag = normalize_cables_in_bag(bag)
    if include_contacts:
        bag = await with_contacts(bag, nautobot_service, credentials, device_id)
    return bag


def _with_attributes(
    device: DeviceContext, detail: dict[str, Any], bag: dict[str, Any]
) -> DeviceContext:
    platform_raw = detail.get("platform")
    platform = platform_raw if isinstance(platform_raw, dict) else {}
    return device.model_copy(
        update={
            "attribute_bags": {**device.attribute_bags, "nautobot": bag},
            "platform": platform.get("name") or device.platform,
            "network_driver": platform.get("network_driver") or device.network_driver,
            "capabilities": device.capabilities | {Capability.ATTRIBUTES},
            "status": DeviceStatus.OK,
        }
    )


async def _enrich_device(
    *,
    device_id: str,
    device: DeviceContext,
    nautobot_service: NautobotService,
    credentials: NautobotCredentials,
    variables: dict[str, Any],
    query: str,
    case_insensitive_lookup: bool,
    normalize_cables: bool = False,
    include_contacts: bool = False,
) -> DeviceContext | Fail:
    """One device. Any exception is turned into a failed device by the runner."""
    nautobot_device_id = await resolve_nautobot_device_id(
        nautobot_service=nautobot_service,
        credentials=credentials,
        device=device,
        case_insensitive=case_insensitive_lookup,
    )
    if nautobot_device_id is None:
        return Fail(
            "not_found",
            f"No Nautobot device found for workflow device {device_id} "
            f"(name={device.name!r}, ip={device.primary_ip4!r})",
            failure=NOT_FOUND,
        )

    detail = await _fetch_device(
        nautobot_service, credentials, nautobot_device_id, variables, query
    )
    if detail is None:
        return Fail(
            "not_found",
            f"No Nautobot data returned for device {device_id}",
            failure=NOT_FOUND,
        )

    bag = await _nautobot_bag(
        detail,
        nautobot_service=nautobot_service,
        credentials=credentials,
        device_id=nautobot_device_id,
        normalize_cables=normalize_cables,
        include_contacts=include_contacts,
    )
    return _with_attributes(device, detail, bag)


async def execute(
    *,
    config: dict[str, Any],
    context: WorkflowContext,
    run: WorkflowRun,
    artifact_service: ArtifactService,
    node_id: str,
    device_sessions: DeviceSessionPool,
) -> list[StepOutcome]:
    del artifact_service

    parsed = _parse_config(config)
    if not context.devices:
        return [StepOutcome(name="success", context=context)]

    credentials, nautobot_service = _bind_nautobot(run, parsed.source_id)
    variables = build_attribute_variables(parsed.list_of_attributes)
    # The cable selection differs between Nautobot versions, so the query is built per source.
    query = await device_query_for_groups(
        nautobot_service,
        credentials,
        normalize_attribute_groups(parsed.list_of_attributes),
    )

    logger.info(
        "get-nautobot-attributes run_id=%s source_id=%s devices=%d attributes=%s",
        log_run_id(run),
        parsed.source_id,
        len(context.devices),
        parsed.list_of_attributes,
    )

    async def work(device_id: str, device: DeviceContext) -> DeviceContext | Fail:
        return await _enrich_device(
            device_id=device_id,
            device=device,
            nautobot_service=nautobot_service,
            credentials=credentials,
            variables=variables,
            query=query,
            case_insensitive_lookup=parsed.case_insensitive_lookup,
            normalize_cables=parsed.normalize_cables,
            include_contacts=CONTACTS_GROUP in parsed.list_of_attributes,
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
        "get-nautobot-attributes returning %d/%d devices run_id=%s",
        len(batch.ok),
        len(context.devices),
        log_run_id(run),
    )
    return build_outcomes(context, batch.ok, batch.failed)

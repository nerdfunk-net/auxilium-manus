"""TextFSM / Genie normalisation of raw run-command output."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from sqlalchemy.orm import Session

import service_factory
from models.workflow_context import Capability, DeviceContext
from services.execution.run_events_reporter import current_run_event_context, emit_run_event
from services.network.pyats.platform import UnsupportedPlatformError, resolve_pyats_os
from services.parsing.textfsm_templates import NO_NTC_MATCH
from services.pyats.common.exceptions import PyATSAPIError, PyATSValidationError
from services.pyats.genie_parse import cap_shim_text, command_answers, device_payload
from services.pyats.source_config_service import (
    PyATSSourceConfigService,
    PyATSSourceNotFoundError,
)
from workflow_steps.common.ttp_parse import TtpRun

logger = logging.getLogger(__name__)


def enrich_with_textfsm(
    *,
    success_devices: dict[str, DeviceContext],
    raw_outputs_by_device: dict[str, dict[str, str | None]],
    parsed_output_key: str,
    run_id: Any,
    parse_errors: dict[str, dict[str, str]] | None = None,
) -> dict[str, DeviceContext]:
    """Normalize netmiko's TextFSM output into the same inline shape Genie
    enrichment uses (``parsed.<parsed_output_key>.<command> = {"parsed", "error"}``),
    so a downstream step reads structured command output the same way
    regardless of which parser produced it.

    Non-fatal per command, matching Genie: netmiko falls back to returning the
    raw device text unchanged when no TextFSM template matches a command, so
    that command's output is ``None`` here -- record it as an error
    on that one command instead of failing the whole device.
    """
    enriched: dict[str, DeviceContext] = dict(success_devices)
    ok_count = 0
    error_count = 0
    for device_id, device in success_devices.items():
        raw_outputs = raw_outputs_by_device.get(device_id) or {}
        if not raw_outputs:
            continue
        parsed_entry: dict[str, Any] = {}
        for command, output in raw_outputs.items():
            # ``None``: netmiko returned the device's raw text (no template matched).
            if output is None:
                parsed_entry[command] = {
                    "parsed": None,
                    "error": (parse_errors or {}).get(device_id, {}).get(command, NO_NTC_MATCH),
                }
                error_count += 1
                continue
            parsed_entry[command] = {"parsed": json.loads(output), "error": None}
            ok_count += 1
        parsed = dict(device.parsed)
        parsed[parsed_output_key] = parsed_entry
        enriched[device_id] = device.model_copy(
            update={
                "parsed": parsed,
                "capabilities": device.capabilities | {Capability.PARSED},
            }
        )

    logger.info(
        "run-command textfsm parsing finished run_id=%s devices=%d commands_ok=%d "
        "commands_error=%d",
        run_id,
        len(enriched),
        ok_count,
        error_count,
    )
    return enriched


async def enrich_with_ttp(
    *,
    success_devices: dict[str, DeviceContext],
    raw_outputs_by_device: dict[str, dict[str, str | None]],
    parsed_output_key: str,
    ttp: TtpRun,
    run_id: Any,
) -> dict[str, DeviceContext]:
    """TTP-parse each device's raw output in the shim; same inline shape as the other parsers.

    Non-fatal per command, as Genie: the device's commands already succeeded.
    """
    outputs = {
        device_id: {
            c: o
            for c, o in (raw_outputs_by_device.get(device_id) or {}).items()
            if o is not None  # an empty output is sent too: every command gets its entry
        }
        for device_id in success_devices
    }
    wanted = [device_id for device_id, commands in outputs.items() if commands]
    entries = await asyncio.gather(*(ttp.parse(outputs[device_id]) for device_id in wanted))
    enriched = dict(success_devices)
    for device_id, parsed_entry in zip(wanted, entries, strict=True):
        device = enriched[device_id]
        enriched[device_id] = device.model_copy(
            update={
                "parsed": {**device.parsed, parsed_output_key: parsed_entry},
                "capabilities": device.capabilities | {Capability.PARSED},
            }
        )
    logger.info("run-command ttp parsing finished run_id=%s devices=%d", run_id, len(wanted))
    return enriched


async def _report_genie_skipped(*, device_count: int, exc: Exception) -> None:
    """One warning run event: the step ends ``success`` without parsed output, so say so.

    Only the error class is named: the exception text is another system's and stays in the log.
    """
    context = current_run_event_context()
    if context is None:
        return
    noun = "device" if device_count == 1 else "devices"
    message = (
        f"Genie parsing was skipped for {device_count} {noun} ({type(exc).__name__}): "
        "the commands succeeded, but their output has no parsed result."
    )
    # emit_run_event is a blocking database write: keep it off the event loop.
    await asyncio.to_thread(
        emit_run_event,
        context,
        kind="genie_parse_skipped",
        message=message,
        level="warning",
    )


async def enrich_with_genie(
    *,
    success_devices: dict[str, DeviceContext],
    raw_outputs_by_device: dict[str, dict[str, str | None]],
    pyats_source_id: str,
    parsed_output_key: str,
    network_driver_override: str | None,
    db: Session,
    run_id: Any,
) -> dict[str, DeviceContext]:
    """Genie-parse each device's already-fetched raw output via the pyATS shim.

    Non-fatal by design: a device whose raw command execution already
    succeeded must not become FAILED just because Genie infrastructure is
    unreachable or has no parser for a given command -- see "Chosen design"
    in the plan this implements.
    """
    payload: dict[str, dict[str, Any]] = {}
    for device_id, device in success_devices.items():
        raw_outputs = raw_outputs_by_device.get(device_id) or {}
        if not raw_outputs:
            continue
        try:
            os_name = resolve_pyats_os(
                network_driver=device.network_driver,
                platform=device.platform,
                override=network_driver_override,
            )
        except UnsupportedPlatformError:
            # Non-fatal by design: the raw output stays, only the Genie parse is skipped.
            logger.warning("Genie parse skipped: no pyATS os for device_id=%s", device_id)
            continue
        payload[device_id] = device_payload(
            os_name,
            # always set without TextFSM
            ((command, output) for command, output in raw_outputs.items() if output is not None),
        )

    if not payload:
        return success_devices

    try:
        credentials = PyATSSourceConfigService(db).resolve_credentials(pyats_source_id)
        shim = service_factory.get_pyats_app_service()
        response = await shim.parse_batch(credentials, devices=payload)
    except (PyATSSourceNotFoundError, PyATSValidationError, PyATSAPIError) as exc:
        logger.warning(
            "run-command genie parsing unavailable, skipping enrichment run_id=%s error=%s",
            run_id,
            exc,
        )
        await _report_genie_skipped(device_count=len(payload), exc=exc)
        return success_devices

    raw_results: dict[str, Any] = response.get("results") or {}
    enriched: dict[str, DeviceContext] = dict(success_devices)
    ok_count = 0
    error_count = 0
    for device_id in raw_results:
        device = enriched.get(device_id)
        if device is None:
            continue
        commands = command_answers(response, device_id) or {}
        parsed_entry: dict[str, Any] = {}
        for command, entry in commands.items():
            parsed_entry[command] = {
                "parsed": entry.get("parsed"),
                # the shim's text is another system's: plain and capped before it is stored
                "error": cap_shim_text(entry.get("error")),
            }
            if entry.get("error"):
                error_count += 1
            else:
                ok_count += 1
        parsed = dict(device.parsed)
        parsed[parsed_output_key] = parsed_entry
        enriched[device_id] = device.model_copy(
            update={
                "parsed": parsed,
                "capabilities": device.capabilities | {Capability.PARSED},
            }
        )

    logger.info(
        "run-command genie parsing finished run_id=%s devices=%d commands_ok=%d commands_error=%d",
        run_id,
        len(raw_results),
        ok_count,
        error_count,
    )
    return enriched

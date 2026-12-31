"""One device's neighbours, from Nautobot's cabling or from the device itself.

The device is named, never addressed: the host, platform and driver come from the chosen Nautobot
source (``device_access``). A live read runs catalogued commands with the user's own credential,
and only parsed neighbour fields leave this module, never the device's output.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from typing import Any

from nautobot_read.errors import EXPECTED_ERRORS
from nautobot_read.queries import dcim

from models.topology_map import (
    MAX_LINKS_PER_DEVICE,
    LiveNeighborsRequest,
    NautobotNeighborsRequest,
    NeighborLink,
    NeighborsResponse,
)
from services.ai_assistant.device_access import (
    DEVICE_DRIVERS,
    DbDeviceCommandRunner,
    DeviceCommandRunner,
    DeviceResolver,
    ResolvedDevice,
    SourceDeviceResolver,
    netmiko_device_type,
)
from services.ai_assistant.device_exec_service import run_budget_seconds
from services.ai_assistant.device_families import DEFAULT_VRF, family_of
from services.ai_assistant.nautobot_query_reader import (
    DbNautobotQueryReader,
    NautobotQueryReader,
)
from services.ai_assistant.output_parser import parse_outputs
from services.neighbors import catalogue
from services.neighbors.inventory_lookup import lookup_address, lookup_name
from services.neighbors.matching import documented_from_interfaces, match_inventory
from services.neighbors.records import clean_text, records_from_entries
from services.parsing.textfsm_templates import CustomTemplatesError, aload_custom_templates

logger = logging.getLogger(__name__)

PAGE = 100
MAX_INTERFACES = 2000
_CUT_NOTE = "Not every link of this device is shown: it has too many."


class TopologyMapError(Exception):
    """The neighbours cannot be read; the message is safe to show."""


def _response(
    device: ResolvedDevice, links: Sequence[NeighborLink], notes: list[str]
) -> NeighborsResponse:
    if len(links) > MAX_LINKS_PER_DEVICE:
        notes = [*notes, _CUT_NOTE]
    return NeighborsResponse(
        name=device.name,
        ip=device.host or None,
        links=list(links[:MAX_LINKS_PER_DEVICE]),
        notes=notes,
    )


# -- Nautobot ------------------------------------------------------------------------------------


async def _documented(query_ctx: Any, device_id: str) -> tuple[list[dict[str, str]], bool]:
    documented: list[dict[str, str]] = []
    offset = 0
    while offset < MAX_INTERFACES:
        answer = await dcim.list_interfaces(
            query_ctx, device=device_id, cabled_only=True, limit=PAGE, offset=offset
        )
        documented.extend(documented_from_interfaces(answer))
        if not answer.get("has_more") or not answer.get("returned"):
            return documented, True
        offset += int(answer["returned"])
    return documented, False


async def nautobot_neighbors(
    request: NautobotNeighborsRequest,
    *,
    resolver: DeviceResolver,
    reader: NautobotQueryReader,
) -> NeighborsResponse:
    device = await resolver.resolve_without_address(request.device_name)
    try:
        documented, complete = await _documented(await reader.context(), device.device_id)
    except EXPECTED_ERRORS as exc:
        raise TopologyMapError(str(exc)) from exc
    links = [
        NeighborLink(
            local_port=clean_text(item["local_interface"]),
            neighbor=clean_text(item["remote_device"]),
            neighbor_port=clean_text(item["remote_interface"]),
            via="cable",
            in_inventory=True,
        )
        for item in documented
        if clean_text(item["remote_device"])
    ]
    return _response(device, links, [] if complete else [_CUT_NOTE])


# -- live ----------------------------------------------------------------------------------------


def _driver(device: ResolvedDevice, chosen: str | None) -> str:
    """The inventory's driver; the user's choice only where the inventory has none that is known."""
    if chosen is not None and chosen not in DEVICE_DRIVERS:
        raise TopologyMapError("Unknown device type")
    driver = netmiko_device_type(device.network_driver, device.platform) or chosen
    if driver is None:
        raise TopologyMapError(
            "The platform of this device is not known. Choose its device type and read it again."
        )
    return driver


async def _run(
    runner: DeviceCommandRunner,
    device: ResolvedDevice,
    commands: list[str],
    request: LiveNeighborsRequest,
    user_id: int,
    driver: str,
) -> Sequence[tuple[str, str]]:
    budget = run_budget_seconds(len(commands))
    try:
        output = await asyncio.wait_for(
            runner.run(
                device,
                commands,
                credential_id=request.credential_id,
                user_id=user_id,
                network_driver=driver,
            ),
            timeout=budget,
        )
    except TimeoutError as exc:
        raise TopologyMapError(f"The device did not finish within {budget:g} seconds") from exc
    logger.info(
        "topology_map_live user=%s device=%s success=%s", user_id, device.device_id, output.success
    )
    if not output.success:
        raise TopologyMapError(clean_text(output.error, 300) or "The device could not be read")
    return output.outputs


async def _records(
    driver: str, family: str, outputs: Sequence[tuple[str, str]]
) -> tuple[list[dict[str, Any]], list[str]]:
    try:
        templates = await aload_custom_templates()
    except CustomTemplatesError as exc:
        logger.warning("The custom TextFSM templates are unusable", exc_info=True)
        raise TopologyMapError("The custom TextFSM templates are unusable") from exc
    entries = await parse_outputs(
        parser="textfsm",
        outputs=outputs,
        network_driver=driver,
        platform=None,
        genie=None,
        templates=templates,
    )
    steps = {
        command: step
        for command, _ in outputs
        if (step := catalogue.classify_command(family, command))
    }
    records, errors, _ = records_from_entries(entries, steps)
    return records, [f"{item['command']}: {item['error']}" for item in errors]


def _live_link(record: dict[str, Any]) -> NeighborLink:
    verdict = record.get("inventory") or {}
    matched = verdict.get("matched") is True
    return NeighborLink(
        local_port=record.get("local_interface") or "",
        neighbor=verdict["device"] if matched else record["neighbor_name"],
        neighbor_port=record.get("neighbor_interface") or "",
        neighbor_ip=record.get("neighbor_ip"),
        via=record["protocol"],
        in_inventory=matched,
        # ``matched: None`` is "unclear", which must not read as "not in the inventory".
        inventory_note=verdict.get("note") if verdict.get("matched") is None else None,
    )


async def live_neighbors(
    request: LiveNeighborsRequest,
    *,
    user_id: int,
    resolver: DeviceResolver,
    runner: DeviceCommandRunner,
) -> NeighborsResponse:
    device = await resolver.resolve(request.device_name)
    driver = _driver(device, request.network_driver)
    family = family_of(driver)
    try:
        plan = catalogue.plan_discovery(family or "", "l2", "", DEFAULT_VRF)
    except catalogue.UnsupportedDiscoveryError as exc:
        raise TopologyMapError(str(exc)) from exc
    outputs = await _run(runner, device, plan.commands, request, user_id, driver)
    records, notes = await _records(driver, family or "", outputs)
    records = await match_inventory(
        records,
        lambda name: lookup_name(resolver, name),
        lambda address: lookup_address(resolver, address),
    )
    links = [_live_link(r) for r in records if r.get("neighbor_name")]
    return _response(device, links, notes)


# -- production wiring ---------------------------------------------------------------------------


def build_resolver(user_id: int, source_id: str) -> DeviceResolver:
    return SourceDeviceResolver(user_id, source_id)


def build_reader(user_id: int, source_id: str) -> NautobotQueryReader:
    # The router has its own rate limit; the assistant's budget is not spent here.
    return DbNautobotQueryReader(user_id, only_source=source_id, budget=False)


def build_runner() -> DeviceCommandRunner:
    return DbDeviceCommandRunner()

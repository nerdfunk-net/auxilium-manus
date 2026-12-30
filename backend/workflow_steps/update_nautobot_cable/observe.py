"""What each device reported, translated to Nautobot interface ids."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from models.workflow_context import DeviceContext
from services.nautobot.common.exceptions import NautobotAmbiguousMatchError
from services.parsing.neighbors import (
    NeighborFields,
    TableKind,
    classify_neighbor_table,
    neighbor_fields,
)
from services.workflow_context.attribute_path import resolve_device_attribute_raw
from workflow_steps.update_nautobot_cable.inventory import (
    CableInventory,
    Port,
    UnconfirmedNeighborError,
    find_port,
)
from workflow_steps.update_nautobot_cable.planner import Link

logger = logging.getLogger(__name__)


@dataclass
class Observation:
    """One device's neighbour table.

    ``own_ports``: its interfaces. ``reported``: every port an entry names. ``touched``: the
    ports whose changes are reported on this device. ``complete``: the table was read and every
    local interface was found, so an unreported cable of this device may be stale.
    """

    own_ports: set[str] = field(default_factory=set)
    reported: set[str] = field(default_factory=set)
    links: list[Link] = field(default_factory=list)
    # "'<interface>' on '<device>'" for every named interface Nautobot does not have.
    missing: list[str] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    complete: bool = False

    @property
    def touched(self) -> set[str]:
        return self.own_ports | self.reported

    def skip(self, row: NeighborFields, reason: str) -> None:
        self.skipped.append(
            {
                "local_interface": row.local_interface,
                "neighbor": row.name,
                "neighbor_interface": row.remote_port,
                "reason": reason,
            }
        )


def _table(value: Any) -> list[dict[str, Any]] | None:
    # Run Command stores {"parsed": ..., "error": ...}; a path one segment short lands on it.
    if isinstance(value, dict) and "parsed" in value:
        value = None if value.get("error") else value["parsed"]
    if isinstance(value, list) and all(isinstance(row, dict) for row in value):
        return value
    if isinstance(value, str):
        table = classify_neighbor_table(value)
        if table.kind in (TableKind.ROWS, TableKind.EMPTY):
            return table.rows
    return None


def neighbor_rows(device: DeviceContext, path: str) -> list[dict[str, Any]]:
    """The parsed neighbour rows at ``path``. Anything else raises ``ValueError``."""
    rows = _table(resolve_device_attribute_raw(device, path))
    if rows is None or not all(neighbor_fields(row).local_interface for row in rows):
        raise ValueError(f"no parsed neighbor table at {path!r}")
    return rows


async def _remote_port(
    row: NeighborFields, inventory: CableInventory, observation: Observation
) -> Port | None:
    try:
        device_id = await inventory.neighbor_device_id(row.name, row.address)
    except NautobotAmbiguousMatchError:
        observation.skip(row, "neighbor_ambiguous")
        return None
    except UnconfirmedNeighborError:
        observation.skip(row, "neighbor_name_not_confirmed")
        return None
    if device_id is None:
        observation.skip(row, "neighbor_not_found")
        return None
    port = find_port(await inventory.ports(device_id, row.name), row.remote_port)
    if port is None:
        observation.skip(row, "remote_interface_not_found")
        observation.missing.append(f"{row.remote_port!r} on {row.name!r}")
    return port


async def _observe_row(
    row: NeighborFields,
    device_name: str,
    ports: dict[str, Port],
    inventory: CableInventory,
    observation: Observation,
) -> None:
    local = find_port(ports, row.local_interface)
    if local is None:
        observation.complete = False
        observation.skip(row, "local_interface_not_found")
        observation.missing.append(f"{row.local_interface!r} on {device_name!r}")
        return
    observation.reported.add(local.id)
    remote = await _remote_port(row, inventory, observation)
    if remote is None:
        return
    observation.reported.add(remote.id)
    if local.cableable and remote.cableable:
        observation.links.append(Link(local.id, remote.id))
    else:
        observation.skip(row, "interface_not_cableable")


async def observe_device(
    *, device_id: str, device_name: str, rows: list[dict[str, Any]], inventory: CableInventory
) -> Observation:
    ports = await inventory.ports(device_id, device_name)
    # An empty table is never a reason to delete: a dropped session looks the same.
    observation = Observation(own_ports={p.id for p in ports.values()}, complete=bool(rows))
    for row in rows:
        await _observe_row(neighbor_fields(row), device_name, ports, inventory, observation)
    for entry in observation.skipped:
        logger.warning("update-nautobot-cable skipped device=%s %s", device_name, entry)
    return observation

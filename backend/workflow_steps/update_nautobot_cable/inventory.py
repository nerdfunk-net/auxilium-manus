"""The Nautobot devices, interfaces and cables a run looks at, each read once."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from services.ai_assistant.neighbors.matching import candidate_names
from services.nautobot.client import NautobotService
from services.nautobot.credentials import NautobotCredentials
from services.nautobot.managers.cable_manager import CableManager
from services.network.interface_names import canonical_interface_name
from workflow_steps.common.nautobot_resolve import (
    find_device_id_by_name,
    find_device_id_by_primary_ip,
)
from workflow_steps.update_nautobot_cable.planner import Cable

# Nautobot refuses a cable on these interface types.
_UNCABLEABLE_TYPES = frozenset({"virtual", "lag"})


# The connector keys of a cable with one connector per side (Nautobot 3.2+ ``terminations``).
_SINGLE_CONNECTORS = frozenset({"a1", "b1"})


class UnconfirmedNeighborError(Exception):
    """Only the host part of the CDP name matched and the management address does not agree."""


@dataclass(frozen=True)
class Port:
    id: str
    name: str
    cableable: bool


def _port(row: dict[str, Any]) -> Port:
    kind = row.get("type")
    value = kind.get("value") if isinstance(kind, dict) else kind
    return Port(str(row["id"]), str(row.get("name") or ""), value not in _UNCABLEABLE_TYPES)


def _cable(row: dict[str, Any]) -> Cable:
    # Nautobot 3.2+ lists every connector; the termination_a/b fields are connector 1 only.
    terminations = row.get("terminations") or {}
    ends = {str(t["id"]) for t in terminations.values() if t and t.get("id")}
    return Cable(
        other_ids=frozenset(ends - {row.get("termination_a_id"), row.get("termination_b_id")}),
        multi_connector=bool(set(terminations) - _SINGLE_CONNECTORS),
        id=str(row["id"]),
        a_id=str(row.get("termination_a_id") or ""),
        b_id=str(row.get("termination_b_id") or ""),
        a_type=str(row.get("termination_a_type") or ""),
        b_type=str(row.get("termination_b_type") or ""),
    )


@dataclass
class CableInventory:
    nautobot: NautobotService
    credentials: NautobotCredentials
    manager: CableManager
    cables: dict[str, Cable] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)
    _ports: dict[str, dict[str, Port]] = field(default_factory=dict)
    _neighbors: dict[str, str | None] = field(default_factory=dict)

    async def ports(self, device_id: str, device_name: str) -> dict[str, Port]:
        """The device's interfaces by canonical lower-case name; also loads its cables."""
        if device_id not in self._ports:
            rows = await self.manager.list_interfaces(device_id)
            cables = await self.manager.list_cables(device_id)
            found = [_port(row) for row in rows]
            self.labels.update({p.id: f"{device_name} {p.name}" for p in found})
            self.cables.update({c.id: c for c in map(_cable, cables)})
            self._ports[device_id] = {canonical_interface_name(p.name).lower(): p for p in found}
        return self._ports[device_id]

    async def neighbor_device_id(self, name: str, address: str) -> str | None:
        """By full system name, else host part or primary IP. Ambiguity raises.

        A host-part match alone is not enough to write a cable (two sites may reuse short
        names): the management address must name the same device.
        """
        key = f"{name.lower()}|{address}"
        if key not in self._neighbors:
            self._neighbors[key] = await self._find_neighbor(name, address)
        return self._neighbors[key]

    async def _find_neighbor(self, name: str, address: str) -> str | None:
        for index, candidate in enumerate(candidate_names(name)):
            found = await find_device_id_by_name(
                nautobot_service=self.nautobot,
                credentials=self.credentials,
                name=candidate,
                case_insensitive=True,
            )
            if not found:
                continue
            if index > 0 and found != await self._find_by_address(address):
                raise UnconfirmedNeighborError
            return found
        return await self._find_by_address(address)

    async def _find_by_address(self, address: str) -> str | None:
        if not address:
            return None
        return await find_device_id_by_primary_ip(
            nautobot_service=self.nautobot, credentials=self.credentials, ip_address=address
        )

    def label(self, port_id: str) -> str:
        return self.labels.get(port_id, port_id)


def find_port(ports: dict[str, Port], name: str) -> Port | None:
    return ports.get(canonical_interface_name(name).lower())

"""The per-device result of a cable plan."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from workflow_steps.update_nautobot_cable.apply import Applied
from workflow_steps.update_nautobot_cable.inventory import CableInventory
from workflow_steps.update_nautobot_cable.observe import Observation


def _names(ports: Iterable[str], inventory: CableInventory) -> str:
    return " <-> ".join(sorted(inventory.label(port) for port in ports))


def device_report(
    observation: Observation, applied: Applied, inventory: CableInventory
) -> dict[str, Any]:
    """The part of ``applied`` that touches this device's ports, as names."""
    mine = observation.touched

    def named(items: Iterable[Any]) -> list[str]:
        return [_names(item.ports, inventory) for item in items if item.ports & mine]

    skipped = [
        {"link": _names(link.ports, inventory), "reason": reason}
        for link, reason in applied.skipped
        if link.ports & mine
    ]
    return {
        "created": named(applied.created),
        "deleted": named(applied.deleted),
        "kept": named(applied.kept),
        "skipped": [*observation.skipped, *skipped],
    }


def device_failures(observation: Observation, applied: Applied) -> list[str]:
    return [message for ports, message in applied.failed if ports & observation.touched]


def totals(applied: Applied, observations: Iterable[Observation]) -> dict[str, int]:
    return {
        "created": len(applied.created),
        "deleted": len(applied.deleted),
        "kept": len(applied.kept),
        "skipped": len(applied.skipped) + sum(len(o.skipped) for o in observations),
        "failed": len(applied.failed),
    }

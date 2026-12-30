"""Writing a cable plan: every delete first, then the creates."""

from __future__ import annotations

from dataclasses import dataclass, field

from services.nautobot.common.exceptions import NautobotError, NautobotNotFoundError
from workflow_steps.update_nautobot_cable.inventory import CableInventory
from workflow_steps.update_nautobot_cable.planner import Cable, CablePlan, Link


@dataclass
class Applied:
    """What happened. ``failed``: (ports, message) of every write Nautobot refused."""

    created: list[Link] = field(default_factory=list)
    kept: list[Link] = field(default_factory=list)
    deleted: list[Cable] = field(default_factory=list)
    skipped: list[tuple[Link, str]] = field(default_factory=list)
    failed: list[tuple[frozenset[str], str]] = field(default_factory=list)


def preview(plan: CablePlan) -> Applied:
    """What ``apply_plan`` would do."""
    return Applied(created=plan.create, kept=plan.keep, deleted=plan.delete, skipped=plan.skip)


async def _exists(inventory: CableInventory, link: Link, device_id: str) -> bool:
    cables = await inventory.manager.list_cables(device_id)
    return any(
        frozenset((row.get("termination_a_id"), row.get("termination_b_id"))) == link.ports
        for row in cables
    )


async def _delete(plan: CablePlan, inventory: CableInventory, applied: Applied) -> None:
    for cable in plan.delete:
        try:
            await inventory.manager.delete_cable(cable.id)
        except NautobotNotFoundError:
            applied.deleted.append(cable)  # already gone, for example by another branch
        except NautobotError as exc:
            applied.failed.append((cable.ports, f"delete failed: {exc}"))
        else:
            applied.deleted.append(cable)


async def _create(
    link: Link, status_id: str, device_id: str, inventory: CableInventory, applied: Applied
) -> None:
    try:
        await inventory.manager.create_cable(link.a_id, link.b_id, status_id)
    except NautobotError as exc:
        # Another fan-out branch reports the same link and may have created it just now.
        if await _exists(inventory, link, device_id):
            applied.kept.append(link)
        else:
            applied.failed.append((link.ports, f"create failed: {exc}"))
    else:
        applied.created.append(link)


async def apply_plan(
    plan: CablePlan,
    *,
    status_id: str,
    inventory: CableInventory,
    owner_of: dict[str, str],
) -> Applied:
    """``owner_of``: interface id -> Nautobot device id, for the ports of the run devices."""
    applied = Applied(kept=list(plan.keep), skipped=list(plan.skip))
    await _delete(plan, inventory, applied)
    blocked = {port for ports, _ in applied.failed for port in ports}
    for link in plan.create:
        if link.ports & blocked:
            applied.skipped.append((link, "old_cable_not_deleted"))
            continue
        device_id = owner_of.get(link.a_id) or owner_of[link.b_id]
        await _create(link, status_id, device_id, inventory, applied)
    return applied

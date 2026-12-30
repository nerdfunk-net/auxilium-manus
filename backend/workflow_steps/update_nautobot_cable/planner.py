"""Which cables to create, keep, delete or leave alone (pure, no I/O).

A port is a Nautobot interface id, so a link is the same link whichever end reported it. The
plan is made once for all devices of a run.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

INTERFACE_TYPE = "dcim.interface"

ADD_ONLY = "add_only"
REPLACE = "replace"
SYNC = "sync"
MODES = (ADD_ONLY, REPLACE, SYNC)

RUN_DEVICES = "run_devices"
ALL_CABLES = "all_cables"
SYNC_SCOPES = (RUN_DEVICES, ALL_CABLES)


@dataclass(frozen=True)
class Link:
    """A connection a device reported: two interface ids."""

    a_id: str
    b_id: str

    @property
    def ports(self) -> frozenset[str]:
        return frozenset((self.a_id, self.b_id))


@dataclass(frozen=True)
class Cable:
    """A cable Nautobot already has."""

    id: str
    a_id: str
    b_id: str
    a_type: str
    b_type: str
    # Breakout cables: ports on further connectors, and whether there are such connectors.
    other_ids: frozenset[str] = frozenset()
    multi_connector: bool = False

    @property
    def ports(self) -> frozenset[str]:
        return frozenset(p for p in (self.a_id, self.b_id, *self.other_ids) if p)

    @property
    def between_interfaces(self) -> bool:
        """A plain interface-to-interface cable, the only kind that is ever deleted."""
        if self.multi_connector:
            return False
        return self.a_type == INTERFACE_TYPE and self.b_type == INTERFACE_TYPE

    def connects(self, link: Link) -> bool:
        if self.multi_connector:
            return link.ports <= self.ports
        return link.ports == self.ports


@dataclass
class CablePlan:
    create: list[Link] = field(default_factory=list)
    keep: list[Link] = field(default_factory=list)
    delete: list[Cable] = field(default_factory=list)
    skip: list[tuple[Link, str]] = field(default_factory=list)


def _unique_links(links: Sequence[Link]) -> list[Link]:
    found: dict[frozenset[str], Link] = {}
    for link in links:
        found.setdefault(link.ports, link)
    return list(found.values())


def _plan_link(
    plan: CablePlan, link: Link, by_port: dict[str, Cable], mode: str, doomed: dict[str, Cable]
) -> None:
    occupying = {c.id: c for port in link.ports if (c := by_port.get(port)) is not None}
    if any(cable.connects(link) for cable in occupying.values()):
        plan.keep.append(link)
    elif not occupying:
        plan.create.append(link)
    elif mode == ADD_ONLY:
        plan.skip.append((link, "port_already_cabled"))
    elif not all(cable.between_interfaces for cable in occupying.values()):
        plan.skip.append((link, "occupied_by_other_cable"))
    else:
        doomed.update(occupying)
        plan.create.append(link)


def _is_stale(cable: Cable, reported: set[str], sync_ports: set[str], scope: str) -> bool:
    """Unreported on both ends, between interfaces, and inside what the scope allows."""
    if not cable.between_interfaces or cable.ports & reported:
        return False
    if scope == ALL_CABLES:
        return bool(cable.ports & sync_ports)
    return cable.ports <= sync_ports


def plan_cables(
    *,
    links: Sequence[Link],
    cables: Sequence[Cable],
    mode: str,
    sync_scope: str,
    reported_ports: set[str],
    sync_ports: set[str],
) -> CablePlan:
    """``reported_ports``: every port a neighbour entry names. ``sync_ports``: the ports of the
    devices whose neighbour table was read completely (only their cables may be stale)."""
    plan = CablePlan()
    by_port = {port: cable for cable in cables for port in cable.ports}
    unique = _unique_links(links)
    uses = Counter(port for link in unique for port in link.ports)
    doomed: dict[str, Cable] = {}
    for link in unique:
        if any(uses[port] > 1 for port in link.ports):
            plan.skip.append((link, "several_neighbors"))
        else:
            _plan_link(plan, link, by_port, mode, doomed)
    if mode == SYNC:
        doomed.update(
            (c.id, c) for c in cables if _is_stale(c, reported_ports, sync_ports, sync_scope)
        )
    plan.delete = list(doomed.values())
    return plan

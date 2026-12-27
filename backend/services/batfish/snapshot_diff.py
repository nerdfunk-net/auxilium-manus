"""Compare two snapshots of one Batfish network with Batfish's differential questions.

A differential answer holds only what differs: identical snapshots give no rows. Columns named
``Snapshot_*`` describe the newer snapshot, ``Reference_*`` the one compared against (verified
against a live coordinator, doc/BATFISH_INTEGRATION.md "Comparing snapshots").
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from services.batfish.credentials import BatfishConnection

if TYPE_CHECKING:
    from services.batfish.client import BatfishService

# check -> the questions it asks, each with its fixed parameters
CHECKS: dict[str, tuple[tuple[str, dict[str, Any]], ...]] = {
    "routes": (("routes", {}),),
    "bgp": (("bgpSessionStatus", {}), ("bgpPeerConfiguration", {})),
    "ospf": (
        ("ospfProcessConfiguration", {}),
        ("ospfInterfaceConfiguration", {}),
        ("ospfSessionCompatibility", {}),
    ),
    "interfaces": (("interfaceProperties", {}),),
    # compareFilters only sees filters present in both snapshots; namedStructures also
    # reports an ACL that was added or removed.
    "acl": (
        ("compareFilters", {}),
        ("namedStructures", {"structureTypes": "IP_Access_List", "ignoreGenerated": True}),
    ),
    "reachability": (("differentialReachability", {}),),
}


@dataclass(frozen=True)
class SnapshotDiff:
    rows: dict[str, dict[str, list[dict[str, Any]]]]  # check -> question -> changed rows
    missing_devices: list[str]  # in the reference only
    added_devices: list[str]  # in the newer snapshot only

    @property
    def counts(self) -> dict[str, int]:
        return {check: sum(map(len, answers.values())) for check, answers in self.rows.items()}

    def changes_by_node(self) -> dict[str, str]:
        """``{node: "routes: 2, acl: 1"}`` for every node that differs."""
        per_node: dict[str, dict[str, int]] = {}
        for check, answers in self.rows.items():
            for row in (row for rows in answers.values() for row in rows):
                for node in row_nodes(row):
                    counts = per_node.setdefault(node, {})
                    counts[check] = counts.get(check, 0) + 1
        summaries = {
            node: ", ".join(f"{check}: {count}" for check, count in counts.items())
            for node, counts in per_node.items()
        }
        summaries.update(dict.fromkeys(self.missing_devices, "device missing"))
        summaries.update(dict.fromkeys(self.added_devices, "device added"))
        return dict(sorted(summaries.items()))


def row_node(row: dict[str, Any]) -> str:
    """The node a differential row is about; the column differs per question."""
    if node := row.get("Node"):
        return str(node)
    for column, key in (("Interface", "hostname"), ("Flow", "ingressNode")):
        value = row.get(column)
        if isinstance(value, dict) and value.get(key):
            return str(value[key])
    return ""


def row_nodes(row: dict[str, Any]) -> list[str]:
    """The row's node, plus the peer of a session row (either snapshot), without duplicates."""
    found = [row_node(row)]
    for side in ("Snapshot", "Reference"):
        found.append(str(row.get(f"{side}_Remote_Node") or ""))
        interface = row.get(f"{side}_Remote_Interface")
        if isinstance(interface, dict):
            found.append(str(interface.get("hostname") or ""))
    return list(dict.fromkeys(node for node in found if node))


def creation_times(entries: Sequence[dict[str, Any]]) -> dict[str, str]:
    """``{snapshot name: creation time or ""}`` of a snapshot listing."""
    return {
        str(e.get("name")): str((e.get("metadata") or {}).get("creationTimestamp") or "")
        for e in entries
    }


def previous_snapshot(entries: Sequence[dict[str, Any]], current: str) -> str | None:
    """The snapshot created last before ``current``, by creation time (names do not sort)."""
    created = creation_times(entries)
    own = created.get(current)
    if not own:
        return None
    earlier = [(stamp, name) for name, stamp in created.items() if stamp and stamp < own]
    return max(earlier)[1] if earlier else None


async def compare_snapshots(
    batfish: BatfishService,
    connection: BatfishConnection,
    *,
    batfish_network: str,
    snapshot: str,
    reference_snapshot: str,
    checks: Sequence[str],
) -> SnapshotDiff:
    async def ask(question: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        return await batfish.differential(
            connection,
            batfish_network=batfish_network,
            snapshot=snapshot,
            reference_snapshot=reference_snapshot,
            question=question,
            params=params,
        )

    presence = await ask("nodeProperties", {"properties": "Configuration_Format"})

    def one_sided_nodes(marker: str) -> list[str]:
        return sorted(
            node for r in presence if r.get("KeyPresence") == marker and (node := row_node(r))
        )

    missing = one_sided_nodes("Only in Reference")
    added = one_sided_nodes("Only in Snapshot")
    # A device that is in one snapshot only is reported once, not as hundreds of changed rows.
    one_sided = {*missing, *added}
    rows = {
        check: {
            question: [row for row in await ask(question, params) if row_node(row) not in one_sided]
            for question, params in CHECKS[check]
        }
        for check in checks
    }
    return SnapshotDiff(rows=rows, missing_devices=missing, added_devices=added)

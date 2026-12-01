"""The contract between the Ask the Net Batfish tools and their reader (doc/AI_TOOL_CHAIN.md §10a).

``BatfishReader`` is what the tools call; ``DbBatfishReader`` (``batfish_reader.py``) implements it
over the coordinator, and the tests implement it with fakes. The three errors are the only ones a
reader raises; their messages are written for the model. Kept apart from both sides so that a tool
module never imports the reader (and its database and coordinator imports), and the reader never
imports a tool module (AT4-02, AT1-04).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


class BatfishAccessError(Exception):
    """No permission, or the source/feature is not available to this user."""


class BatfishInputError(Exception):
    """The request cannot be answered; the message is written for the model and is safe to show."""


class BatfishUnavailableError(Exception):
    """The coordinator could not be reached or failed."""


QueryKind = Literal[
    "routes",
    "traceroute",
    "bgp_sessions",
    "interfaces",
    "facts",
    "acl",
    "reachability",
    "compare_filters",
    "differential_reachability",
    "ip_owners",
    "edges",
]


@dataclass(frozen=True)
class BatfishAnswer:
    rows: list[dict[str, Any]]
    snapshot: str
    snapshot_created: str | None = None
    # Only for the differential kinds: the snapshot ``snapshot`` was compared with.
    reference_snapshot: str | None = None
    reference_created: str | None = None
    # The source cut the table at its preview cap, so ``rows`` is a prefix.
    truncated: bool = False
    # Device names the reader rewrote to Batfish node names (asked -> used), for example
    # ``LAB.local.zz`` -> ``lab``. Empty when every name already was a node name.
    nodes_resolved: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class SnapshotDiagnostics:
    """What Batfish reported while reading a snapshot's configs (three answers, raw rows)."""

    snapshot: str
    snapshot_created: str | None
    file_status: list[dict[str, Any]]
    warnings: list[dict[str, Any]]
    issues: list[dict[str, Any]]
    # Section name -> why it has no rows (the question failed); the other sections still answer.
    unavailable: dict[str, str] = field(default_factory=dict)
    truncated: bool = False
    # Sections whose rows were cut at the preview cap: their counts are lower bounds.
    truncated_sections: tuple[str, ...] = ()


@dataclass(frozen=True)
class DeviceListing:
    """The devices of a snapshot (``nodeProperties`` rows) and their IPs (``ipOwners`` rows)."""

    snapshot: str
    snapshot_created: str | None
    node_rows: list[dict[str, Any]]
    ip_rows: list[dict[str, Any]]
    unavailable: dict[str, str] = field(default_factory=dict)
    # Sections (devices / ips) whose rows were cut at the preview cap: counts are lower bounds.
    truncated_sections: tuple[str, ...] = ()
    nodes_resolved: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class NodeListing:
    """The node (device) names of one snapshot, as Batfish spells them."""

    snapshot: str
    snapshot_created: str | None
    names: tuple[str, ...]


class BatfishReader(Protocol):
    async def list_sources(self) -> list[str]: ...

    async def list_networks(self, source_id: str) -> list[str]: ...

    async def list_snapshots(self, source_id: str, network: str) -> list[dict[str, str]]: ...

    async def query(
        self,
        kind: QueryKind,
        source_id: str,
        network: str,
        snapshot: str | None,
        params: dict[str, Any],
    ) -> BatfishAnswer: ...

    async def snapshot_diagnostics(
        self, source_id: str, network: str, snapshot: str | None
    ) -> SnapshotDiagnostics: ...

    async def node_names(
        self, source_id: str, network: str, snapshot: str | None
    ) -> NodeListing: ...

    async def snapshot_devices(
        self,
        source_id: str,
        network: str,
        snapshot: str | None,
        nodes: list[str],
        with_ips: bool,
    ) -> DeviceListing: ...

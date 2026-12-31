"""Links from any source -> one node per device and one edge per cable. Pure.

Identity (doc/AI_TOOL_CHAIN.md §69): every *read* device (logged into) is its own node. A
neighbour a device reported is that node when its management address says so, else when its name
does. A bare host name and a qualified name are one device only when a single qualified name has
that host part; ``core.a.example`` and ``core.b.example`` are two devices.

A cable reported from both ends is one edge: it is matched on the reporting device's own port,
which is the reliable one (an LLDP neighbour port may be a free-text description).
"""

from __future__ import annotations

import ipaddress
from collections.abc import Sequence
from dataclasses import dataclass, replace

from services.neighbors.matching import host_name, strip_serial
from services.network.interface_names import (
    canonical_interface_name,
    is_complete_interface_name,
)


@dataclass(frozen=True)
class Node:
    """A device known before its links are read: one that was read, or a walk's ``seen`` entry."""

    name: str
    read: bool = False
    ip: str | None = None
    depth: int | None = None
    note: str | None = None  # why it was not visited
    # What the reports of a neighbour said about the inventory, whatever name it is drawn under.
    inventory_name: str | None = None
    inventory_note: str | None = None


@dataclass(frozen=True)
class Link:
    """What ``device`` reported on its ``port``."""

    device: str
    port: str
    neighbor: str
    neighbor_port: str
    neighbor_ip: str | None = None
    via: tuple[str, ...] = ()  # where the report came from, for a caller that says so
    inventory_name: str | None = None  # the neighbour's name in the inventory, when matched
    inventory_note: str | None = None  # why it could not be matched


@dataclass(frozen=True)
class Edge:
    a: int  # index into ``Graph.nodes``
    a_port: str
    b: int
    b_port: str
    # Whether ``b_port`` was reported by ``b`` itself (``a_port`` always is by ``a``).
    b_own: bool = False
    via: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Graph:
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]
    omitted_nodes: int = 0
    omitted_edges: int = 0


def is_address(text: str) -> bool:
    try:
        ipaddress.ip_address(text.strip())
    except ValueError:
        return False
    return True


def _aliases(names: Sequence[str]) -> dict[str, str]:
    """Lower-case name -> key: a bare host name takes the one qualified name that has it."""
    keys = {strip_serial(n).lower() for n in names}
    qualified: dict[str, set[str]] = {}
    for key in keys:
        if host_name(key) != key:
            qualified.setdefault(host_name(key), set()).add(key)
    return {
        key: next(iter(qualified[key])) if len(qualified.get(key, ())) == 1 else key for key in keys
    }


class _Builder:
    def __init__(self, known: Sequence[Node], links: Sequence[Link]) -> None:
        self.alias = _aliases(
            [n.name for n in known] + [x for link in links for x in (link.device, link.neighbor)]
        )
        self.nodes: list[Node] = []
        self.by_name: dict[str, int] = {}
        self.by_ip: dict[str, int] = {}
        self.edges: list[Edge] = []
        # Indices into ``edges`` by end, nodes and port: a report can only join a link it shares a
        # port with, so it is compared with those and not with every link.
        self.by_port: dict[tuple[str, int, int, str], list[int]] = {}
        shared = _shared_addresses(known)
        for node in sorted(known, key=lambda n: not n.read):
            self.add_known(replace(node, ip=None) if node.ip in shared else node)
        self._name_by_address(links)

    def _name_by_address(self, links: Sequence[Link]) -> None:
        """A name reported with a read device's address is that device in every row (H1)."""
        for link in links:
            index = self.by_ip.get(link.neighbor_ip or "")
            if index is not None and self.nodes[index].read and not is_address(link.neighbor):
                self.by_name.setdefault(self.key(link.neighbor), index)

    def key(self, name: str) -> str:
        return self.alias[strip_serial(name).lower()]

    def add_known(self, node: Node) -> None:
        key = self.key(node.name)
        existing = self.by_ip.get(node.ip or "")
        if existing is None and not (node.read and node.ip):
            existing = self.by_name.get(key)
        if existing is None:
            existing = self._append(replace(node, name=strip_serial(node.name)), key)
        if node.ip:
            self.by_ip.setdefault(node.ip, existing)

    def _append(self, node: Node, key: str) -> int:
        self.nodes.append(node)
        index = len(self.nodes) - 1
        self.by_name.setdefault(key, index)
        return index

    def node_of(self, name: str, ip: str | None) -> int:
        key = self.key(name)
        index = self.by_ip.get(ip or "")
        if index is None:
            index = self.by_name.get(key)
        if index is None:
            index = self._append(Node(strip_serial(name)), key)
        else:
            self._relabel(index, strip_serial(name))
        self.by_name.setdefault(key, index)
        if ip:
            self.by_ip.setdefault(ip, index)
        return index

    def _relabel(self, index: int, name: str) -> None:
        """The better label of an unread device: a name over an address, a longer name."""
        node = self.nodes[index]
        if node.read or is_address(name):
            return
        if is_address(node.name) or len(name) > len(node.name):
            self.nodes[index] = replace(node, name=name)

    def add_link(self, link: Link) -> None:
        a = self.node_of(link.device, None)
        b = self.node_of(link.neighbor, link.neighbor_ip)
        self._note_inventory(b, link)
        port = canonical_interface_name(link.port)
        other = canonical_interface_name(link.neighbor_port)
        for index in self._sharing_a_port(a, port, b, other):
            merged = _merge(self.edges[index], a, port, b, other)
            if merged is not None:
                self.edges[index] = replace(merged, via=merged.via | frozenset(link.via))
                self._index_ports(index)
                return
        self.edges.append(Edge(a, port, b, other, via=frozenset(link.via)))
        self._index_ports(len(self.edges) - 1)

    def _sharing_a_port(self, a: int, port: str, b: int, other: str) -> list[int]:
        """The edges ``_merge`` could accept for this report, oldest first."""
        mine, far = port.lower(), other.lower()  # as ``_same_port`` compares
        keys = (("a", a, b, mine), ("b", b, a, mine), ("a", b, a, far))
        return sorted({index for key in keys for index in self.by_port.get(key, ())})

    def _index_ports(self, index: int) -> None:
        edge = self.edges[index]
        for end, port in (("a", edge.a_port), ("b", edge.b_port)):
            if port:
                found = self.by_port.setdefault((end, edge.a, edge.b, port.lower()), [])
                if index not in found:
                    found.append(index)

    def _note_inventory(self, index: int, link: Link) -> None:
        if link.inventory_name is None and link.inventory_note is None:
            return
        node = self.nodes[index]
        self.nodes[index] = replace(
            node,
            inventory_name=node.inventory_name or link.inventory_name,
            inventory_note=node.inventory_note or link.inventory_note,
        )


def _shared_addresses(known: Sequence[Node]) -> set[str]:
    """Addresses two read devices have under different names: they identify neither."""
    names: dict[str, set[str]] = {}
    for node in known:
        if node.read and node.ip:
            names.setdefault(node.ip, set()).add(strip_serial(node.name).lower())
    return {ip for ip, found in names.items() if len({host_name(n) for n in found}) > 1}


def _better_port(new: str, old: str) -> bool:
    """A far port name worth keeping over ``old``: any over none, an interface over text (L4)."""
    if not old:
        return bool(new)
    return is_complete_interface_name(new) and not is_complete_interface_name(old)


def _same_port(first: str, second: str) -> bool:
    return bool(first) and first.lower() == second.lower()


def _merge(edge: Edge, a: int, port: str, b: int, other: str) -> Edge | None:
    """``edge`` updated with a second report of the same cable, or ``None`` if it is another one."""
    if (edge.a, edge.b) == (a, b):
        if _same_port(edge.a_port, port):
            if not edge.b_own and _better_port(other, edge.b_port):
                return replace(edge, b_port=other)
            return edge
        return None
    if (edge.a, edge.b) != (b, a):
        return None
    # The other end reports: ``port`` is its own port, ``other`` is the port of ``edge.a``.
    if _same_port(edge.b_port, port) or (_same_port(edge.a_port, other) and not edge.b_own):
        return replace(edge, b_port=port or edge.b_port, b_own=True)
    return None


def build_graph(known: Sequence[Node], links: Sequence[Link]) -> Graph:
    """``known`` devices and everything ``links`` mention, each device once."""
    builder = _Builder(known, links)
    for link in links:
        if link.device and link.neighbor:
            builder.add_link(link)
    return Graph(tuple(builder.nodes), tuple(builder.edges))


def limit_graph(graph: Graph, *, max_nodes: int, max_edges: int) -> Graph:
    """At most ``max_nodes`` devices (read ones and well connected ones first) and their links."""
    degree = [0] * len(graph.nodes)
    for edge in graph.edges:
        degree[edge.a] += 1
        degree[edge.b] += 1

    def rank(index: int) -> tuple[bool, int, int, int]:
        node = graph.nodes[index]
        depth = node.depth if node.depth is not None else 0
        return (not node.read, depth, -degree[index], index)

    kept = sorted(sorted(range(len(graph.nodes)), key=rank)[:max_nodes])
    part = select_nodes(graph, kept)
    edges = part.edges[:max_edges]
    linked = {i for e in edges for i in (e.a, e.b)}
    # A device that had links and lost all of them to a cut is not drawn on its own.
    lonely = {i for i in range(len(part.nodes)) if degree[kept[i]]} - linked
    drawn = select_nodes(
        Graph(part.nodes, edges), [i for i in range(len(part.nodes)) if i not in lonely]
    )
    return Graph(
        drawn.nodes,
        drawn.edges,
        omitted_nodes=graph.omitted_nodes + len(graph.nodes) - len(drawn.nodes),
        omitted_edges=graph.omitted_edges + len(graph.edges) - len(drawn.edges),
    )


def select_nodes(graph: Graph, indices: Sequence[int]) -> Graph:
    """The nodes at ``indices`` (kept in their order) and the links between them."""
    kept = sorted(set(indices))
    new_index = {old: new for new, old in enumerate(kept)}
    edges = tuple(
        replace(e, a=new_index[e.a], b=new_index[e.b])
        for e in graph.edges
        if e.a in new_index and e.b in new_index
    )
    return Graph(
        tuple(graph.nodes[i] for i in kept), edges, graph.omitted_nodes, graph.omitted_edges
    )

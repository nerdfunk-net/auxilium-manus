"""The links of the devices on a Topology Map -> one graph. Pure."""

from __future__ import annotations

from typing import get_args

from models.topology_map import (
    DiagramLink,
    DiagramNode,
    DiagramRequest,
    DiagramResponse,
    LinkOrigin,
)
from services.network.interface_names import short_interface_name
from services.topology.graph import (
    Graph,
    Link,
    Node,
    build_graph,
    limit_graph,
    select_nodes,
)

MAX_DRAWN_NODES = 150
MAX_DRAWN_EDGES = 300


def _links(request: DiagramRequest) -> list[Link]:
    found = [
        Link(
            device=device.name,
            port=link.local_port,
            neighbor=link.neighbor,
            neighbor_port=link.neighbor_port,
            neighbor_ip=link.neighbor_ip,
            via=(link.via,),
            inventory_name=link.neighbor if link.in_inventory else None,
            inventory_note=link.inventory_note,
        )
        for device in request.devices
        for link in device.links
    ]
    # Last, so a hand-made link with the same port joins the discovered one.
    found.extend(Link(m.a, m.a_port, m.b, m.b_port, via=("manual",)) for m in request.manual_links)
    return found


def _graph(request: DiagramRequest) -> Graph:
    known = [Node(d.name, read=True, ip=d.ip or None) for d in request.devices]
    graph = build_graph(known, _links(request))
    if request.hide_neighbors:
        graph = select_nodes(graph, [i for i, node in enumerate(graph.nodes) if node.read])
    return limit_graph(graph, max_nodes=MAX_DRAWN_NODES, max_edges=MAX_DRAWN_EDGES)


def _node(index: int, node: Node) -> DiagramNode:
    in_inventory = node.read or node.inventory_name is not None
    return DiagramNode(
        id=f"n{index + 1}",
        name=node.name,
        added=node.read,
        in_inventory=in_inventory,
        inventory_name=None if node.read else node.inventory_name,
        inventory_note=None if in_inventory else node.inventory_note,
    )


def build_diagram(request: DiagramRequest) -> DiagramResponse:
    graph = _graph(request)
    return DiagramResponse(
        nodes=[_node(index, node) for index, node in enumerate(graph.nodes)],
        links=[
            DiagramLink(
                a_id=f"n{edge.a + 1}",
                a=graph.nodes[edge.a].name,
                a_port=edge.a_port,
                a_label=short_interface_name(edge.a_port) if edge.a_port else "",
                b_id=f"n{edge.b + 1}",
                b=graph.nodes[edge.b].name,
                b_port=edge.b_port,
                b_label=short_interface_name(edge.b_port) if edge.b_port else "",
                via=[origin for origin in get_args(LinkOrigin) if origin in edge.via],
            )
            for edge in graph.edges
        ],
        omitted_nodes=graph.omitted_nodes,
        omitted_links=graph.omitted_edges,
    )

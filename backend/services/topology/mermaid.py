"""A topology graph as Mermaid ``flowchart`` source. Pure.

Names, ports and notes come from neighbouring devices (CDP and LLDP are not authenticated), so a
label keeps only a small set of characters and node ids are generated: device text can never be
read as Mermaid syntax, markup or a directive. IP addresses are never drawn.
"""

from __future__ import annotations

import re

from services.ai_assistant.topology.graph import Edge, Graph, Node, is_address
from services.network.interface_names import short_interface_name

MAX_LABEL_CHARS = 60
UNNAMED = "unnamed device"
_UNSAFE = re.compile(r"[^A-Za-z0-9 ._:/()\-]+")


def safe_label(text: str) -> str:
    return _UNSAFE.sub("_", text).strip()[:MAX_LABEL_CHARS]


def _node_line(index: int, node: Node) -> str:
    name = UNNAMED if is_address(node.name) else safe_label(node.name) or UNNAMED
    if node.note:
        name = f"{name} ({safe_label(node.note.replace('_', ' '))})"
    style = "" if node.read else ":::unread"
    return f'  n{index + 1}["{name}"]{style}'


def _edge_line(edge: Edge) -> str:
    ports = [safe_label(short_interface_name(p)) for p in (edge.a_port, edge.b_port) if p]
    label = f'|"{" - ".join(ports)}"|' if any(ports) else ""
    return f"  n{edge.a + 1} ---{label} n{edge.b + 1}"


def to_mermaid(graph: Graph) -> str:
    lines = ["flowchart LR"]
    lines += [_node_line(i, node) for i, node in enumerate(graph.nodes)]
    lines += [_edge_line(edge) for edge in graph.edges]
    lines.append("  classDef unread stroke-dasharray: 5 5")
    return "\n".join(lines)

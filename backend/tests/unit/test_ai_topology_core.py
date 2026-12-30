"""Topology graph and Mermaid source (doc/AI_TOOL_CHAIN.md §69)."""

from __future__ import annotations

import pytest

from services.ai_assistant.topology.graph import (
    Link,
    Node,
    build_graph,
    limit_graph,
)
from services.ai_assistant.topology.mermaid import to_mermaid
from services.network.interface_names import short_interface_name


def link(device: str, port: str, neighbor: str, neighbor_port: str, **kw: str | None) -> Link:
    return Link(device, port, neighbor, neighbor_port, **kw)


def names(graph) -> list[str]:
    return sorted(n.name for n in graph.nodes)


def test_both_ends_of_a_cable_are_one_link() -> None:
    graph = build_graph(
        [Node("sw1", read=True), Node("sw2", read=True)],
        [
            link("sw1", "Gi1/0/1", "sw2", "GigabitEthernet0/1"),
            link("sw2", "Gig 0/1", "sw1", "GigabitEthernet1/0/1"),
        ],
    )

    assert names(graph) == ["sw1", "sw2"]
    (edge,) = graph.edges
    assert {edge.a_port, edge.b_port} == {"GigabitEthernet1/0/1", "GigabitEthernet0/1"}


def test_parallel_cables_stay_apart() -> None:
    graph = build_graph(
        [Node("sw1", read=True)],
        [link("sw1", "Gi0/1", "sw2", "Gi0/1"), link("sw1", "Gi0/2", "sw2", "Gi0/2")],
    )

    assert len(graph.edges) == 2


def test_an_lldp_port_description_does_not_add_a_second_link() -> None:
    graph = build_graph(
        [Node("sw1", read=True), Node("sw2", read=True)],
        [
            link("sw1", "Gi0/1", "sw2", "uplink to core"),
            link("sw2", "Gi0/2", "sw1", "Gi0/1"),
        ],
    )

    (edge,) = graph.edges
    assert {edge.a_port, edge.b_port} == {"GigabitEthernet0/1", "GigabitEthernet0/2"}


def test_a_short_name_joins_the_one_qualified_name() -> None:
    graph = build_graph(
        [Node("sw1", read=True)],
        [link("sw1", "Gi0/1", "sw2.example.com(FOC1)", "Gi0/1"), link("sw3", "Gi0/1", "sw2", "")],
    )

    assert names(graph) == ["sw1", "sw2.example.com", "sw3"]


def test_an_ambiguous_short_name_is_not_joined() -> None:
    graph = build_graph(
        [Node("r", read=True)],
        [
            link("r", "Gi0/1", "core.a.example", ""),
            link("r", "Gi0/2", "core.b.example", ""),
            link("r", "Gi0/3", "core", ""),
        ],
    )

    assert names(graph) == ["core", "core.a.example", "core.b.example", "r"]


def test_the_management_ip_identifies_a_device_before_its_name() -> None:
    graph = build_graph(
        [Node("10.0.0.2", read=True, ip="10.0.0.2"), Node("sw1", read=True, ip="10.0.0.1")],
        [link("sw1", "Gi0/1", "SW2.example.com", "Gi0/1", neighbor_ip="10.0.0.2")],
    )

    assert names(graph) == ["10.0.0.2", "sw1"]
    assert len(graph.edges) == 1


def test_limits_keep_read_devices_and_say_what_was_left_out() -> None:
    graph = build_graph(
        [Node("hub", read=True)],
        [link("hub", f"Gi0/{i}", f"leaf{i:02}", "Gi0/0") for i in range(10)],
    )

    cut = limit_graph(graph, max_nodes=4, max_edges=2)

    assert "hub" in names(cut)
    # A device whose cables were all cut is left out too, not drawn on its own.
    assert len(cut.nodes) == 3
    assert len(cut.edges) == 2
    assert (cut.omitted_nodes, cut.omitted_edges) == (8, 8)


def test_mermaid_source_uses_generated_ids_and_marks_unread_devices() -> None:
    graph = build_graph(
        [Node("sw1", read=True)], [link("sw1", "GigabitEthernet0/1", "sw2", "Ethernet1/2")]
    )

    source = to_mermaid(graph)

    assert source.splitlines()[0] == "flowchart LR"
    assert 'n1["sw1"]' in source
    assert 'n2["sw2"]:::unread' in source
    assert 'n1 ---|"Gi0/1 - Eth1/2"| n2' in source


def test_hostile_names_cannot_leave_their_label() -> None:
    hostile = 'x"]; click n1 href "http://evil" %%{init}%% <img src=x> `a` #quot; |'
    graph = build_graph([Node("sw1", read=True)], [link("sw1", hostile, hostile, hostile)])

    source = to_mermaid(graph)

    for bad in ("<img", "%%", "`", "#quot", '"]; click'):
        assert bad not in source
    for line in source.splitlines()[1:]:
        assert line.count('"') in (0, 2)


def test_no_ip_address_is_drawn() -> None:
    graph = build_graph(
        [Node("sw1", read=True)],
        [link("sw1", "Gi0/1", "10.1.2.3", "Gi0/1"), link("sw1", "Gi0/2", "fe80::1", "")],
    )

    source = to_mermaid(graph)

    assert "10.1.2.3" not in source
    assert "fe80" not in source
    assert source.count("unnamed device") == 2


def test_a_neighbour_is_the_read_device_that_has_its_management_address() -> None:
    graph = build_graph(
        [
            Node("lab-core-01", read=True, ip="10.0.0.1"),
            Node("lab-dist-01", read=True, ip="10.0.0.2"),
        ],
        [
            link("lab-core-01", "Gi0/1", "dist-sw1.example.com", "Gi0/2", neighbor_ip="10.0.0.2"),
            # Reported with an address of the link, not the management one: the name still joins
            # it, because another row gave that name the management address.
            link("lab-dist-01", "Gi0/2", "core-sw1.example.com", "Gi0/1", neighbor_ip="10.9.9.1"),
            link("leaf", "Gi0/9", "core-sw1.example.com", "Gi0/3", neighbor_ip="10.0.0.1"),
        ],
    )

    assert names(graph) == ["lab-core-01", "lab-dist-01", "leaf"]
    assert len(graph.edges) == 2


def test_an_address_two_read_devices_share_joins_nothing() -> None:
    graph = build_graph(
        [Node("a", read=True, ip="10.0.0.1"), Node("b", read=True, ip="10.0.0.1")],
        [link("a", "Gi0/1", "c", "Gi0/1", neighbor_ip="10.0.0.1")],
    )

    assert names(graph) == ["a", "b", "c"]


@pytest.mark.parametrize("chassis", ["aabb.ccdd.eeff", "AABB.CCDD.EEFF"])
def test_a_dotted_chassis_id_is_not_a_qualified_name(chassis) -> None:
    graph = build_graph([Node("aabb", read=True)], [link("aabb", "Gi0/1", chassis, "Gi0/1")])

    assert len(graph.nodes) == 2


def test_a_name_replaces_an_address_as_the_label_never_the_reverse() -> None:
    graph = build_graph(
        [],
        [
            link("r", "Gi0/1", "sw1", "", neighbor_ip="10.0.0.5"),
            link("r", "Gi0/2", "10.0.0.5", "", neighbor_ip="10.0.0.5"),
            link("r", "Gi0/3", "10.0.0.6", "", neighbor_ip="10.0.0.6"),
            link("r", "Gi0/4", "sw2", "", neighbor_ip="10.0.0.6"),
        ],
    )

    assert names(graph) == ["r", "sw1", "sw2"]


def test_an_interface_replaces_a_port_description_on_the_same_cable() -> None:
    graph = build_graph(
        [Node("sw1", read=True)],
        [link("sw1", "Gi0/1", "sw2", "uplink"), link("sw1", "Gi0/1", "sw2", "Gi0/7")],
    )

    (edge,) = graph.edges
    assert edge.b_port == "GigabitEthernet0/7"


def test_short_interface_names() -> None:
    assert short_interface_name("GigabitEthernet1/0/1") == "Gi1/0/1"
    assert short_interface_name("Eth1/2") == "Eth1/2"
    assert short_interface_name("mgmt0") == "mgmt0"
    assert short_interface_name("Port-channel5") == "Po5"

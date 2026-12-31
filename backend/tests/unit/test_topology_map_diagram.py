"""Topology Map: links of several devices and sources -> one drawing (doc/TOPOLOGY_MAP.md)."""

from __future__ import annotations

import asyncio
import threading
import time
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from models.topology_map import (
    MAX_LINKS_PER_DEVICE,
    MAX_TOTAL_LINKS,
    DiagramRequest,
    DiagramResponse,
)
from routers.topology_map import draw_map
from services.topology_map.diagram import build_diagram


def _link(port: str, neighbor: str, neighbor_port: str, via: str, ip: str | None = None) -> dict:
    return {
        "local_port": port,
        "neighbor": neighbor,
        "neighbor_port": neighbor_port,
        "neighbor_ip": ip,
        "via": via,
    }


def _request(**kwargs) -> DiagramRequest:
    return DiagramRequest.model_validate(kwargs)


def test_one_cable_seen_by_both_sources_is_one_link_with_both_origins() -> None:
    result = build_diagram(
        _request(
            devices=[
                {"name": "r1", "links": [_link("GigabitEthernet0/1", "r2", "Gi0/2", "cable")]},
                {"name": "r2", "links": [_link("Gi0/2", "r1", "Gi0/1", "cdp")]},
            ]
        )
    )

    assert [(x.a, x.b, x.via) for x in result.links] == [("r1", "r2", ["cable", "cdp"])]
    assert [(n.name, n.added) for n in result.nodes] == [("r1", True), ("r2", True)]


def test_a_neighbour_that_was_not_added_is_dashed_and_can_be_hidden() -> None:
    devices = [{"name": "r1", "links": [_link("Gi0/1", "sw9", "Gi1", "cdp")]}]

    shown = build_diagram(_request(devices=devices))
    hidden = build_diagram(_request(devices=devices, hide_neighbors=True))

    assert [(n.id, n.name, n.added) for n in shown.nodes] == [
        ("n1", "r1", True),
        ("n2", "sw9", False),
    ]
    assert [(x.a_id, x.b_id, x.a_label, x.b_label) for x in shown.links] == [
        ("n1", "n2", "Gi0/1", "Gi1")
    ]
    assert [n.name for n in hidden.nodes] == ["r1"]
    assert hidden.links == []


def test_a_neighbour_joins_an_added_device_by_management_address() -> None:
    result = build_diagram(
        _request(
            devices=[
                {"name": "r1", "links": [_link("Gi0/1", "other-name", "Gi1", "cdp", "10.0.0.2")]},
                {"name": "r2", "ip": "10.0.0.2", "links": []},
            ]
        )
    )

    assert [n.name for n in result.nodes] == ["r1", "r2"]


def test_a_matching_manual_link_is_not_drawn_twice() -> None:
    devices = [
        {"name": "r1", "links": [_link("Gi0/1", "r2", "Gi0/2", "lldp")]},
        {"name": "r2", "links": []},
    ]

    result = build_diagram(
        _request(
            devices=devices,
            manual_links=[
                {"a": "r1", "a_port": "Gi0/1", "b": "r2"},
                {"a": "r2", "b": "r1"},
            ],
        )
    )

    assert sorted(x.via for x in result.links) == [["lldp", "manual"], ["manual"]]


def test_a_manual_link_to_itself_is_refused() -> None:
    with pytest.raises(ValidationError):
        _request(devices=[], manual_links=[{"a": "r1", "b": "R1"}])


def test_a_request_with_too_many_links_in_total_is_refused() -> None:
    links = [_link(f"Gi0/{i}", f"n{i}", "Gi1", "cdp") for i in range(MAX_LINKS_PER_DEVICE)]
    devices = [
        {"name": f"r{i}", "links": links}
        for i in range(MAX_TOTAL_LINKS // MAX_LINKS_PER_DEVICE + 1)
    ]

    with pytest.raises(ValidationError, match="too many links"):
        _request(devices=devices)


def test_the_largest_request_is_drawn_quickly() -> None:
    count = MAX_TOTAL_LINKS // MAX_LINKS_PER_DEVICE
    devices = [
        {
            "name": f"r{d}",
            "links": [
                _link(f"Gi0/{i}", f"n{d}-{i}", "Gi1", "cdp") for i in range(MAX_LINKS_PER_DEVICE)
            ],
        }
        for d in range(count)
    ]
    request = _request(devices=devices)

    started = time.perf_counter()
    result = build_diagram(request)

    assert time.perf_counter() - started < 2
    assert result.omitted_links > 0


def test_many_links_between_the_same_two_devices_are_drawn_quickly() -> None:
    # One name for every device and neighbour: all reports are of one pair.
    count = MAX_TOTAL_LINKS // MAX_LINKS_PER_DEVICE
    links = [
        [_link(f"Gi{d}/{i}", "sw1", f"Te{d}/{i}", "cdp") for i in range(MAX_LINKS_PER_DEVICE)]
        for d in range(count)
    ]
    request = _request(devices=[{"name": "r1", "links": mine} for mine in links])

    started = time.perf_counter()
    result = build_diagram(request)

    assert time.perf_counter() - started < 2
    assert len(result.links) == 300


@pytest.mark.parametrize("order", [("cable", "cdp"), ("cdp", "cable")])
def test_a_neighbour_keeps_its_inventory_name_under_a_longer_one(order) -> None:
    reports = {
        "cable": {**_link("Gi0/1", "sw2", "Gi1", "cable"), "in_inventory": True},
        "cdp": _link("Gi0/2", "sw2.example.com", "Gi2", "cdp"),
    }

    result = build_diagram(
        _request(
            devices=[
                {"name": "r1", "links": [reports[order[0]]]},
                {"name": "r2", "links": [reports[order[1]]]},
            ]
        )
    )

    node = next(n for n in result.nodes if not n.added)
    assert (node.name, node.in_inventory, node.inventory_name) == ("sw2.example.com", True, "sw2")
    assert node.inventory_note is None


def test_a_neighbour_that_could_not_be_looked_up_says_why() -> None:
    link = {**_link("Gi0/1", "sw9", "Gi1", "cdp"), "inventory_note": "not looked up (limit)"}

    result = build_diagram(_request(devices=[{"name": "r1", "links": [link]}]))

    assert [(n.in_inventory, n.inventory_note) for n in result.nodes if not n.added] == [
        (False, "not looked up (limit)")
    ]


def test_the_drawing_is_made_off_the_event_loop() -> None:
    seen: list[bool] = []

    def spy(request: DiagramRequest) -> DiagramResponse:
        seen.append(threading.current_thread() is threading.main_thread())
        return build_diagram(request)

    with patch("routers.topology_map.build_diagram", spy):
        asyncio.run(draw_map(_request(devices=[])))

    assert seen == [False]

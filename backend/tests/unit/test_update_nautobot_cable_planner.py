"""The pure cable planner of update-nautobot-cable."""

from __future__ import annotations

from workflow_steps.update_nautobot_cable.planner import (
    ALL_CABLES,
    RUN_DEVICES,
    Cable,
    Link,
    plan_cables,
)


def _cable(cable_id: str, a: str, b: str, *, b_type: str = "dcim.interface") -> Cable:
    return Cable(id=cable_id, a_id=a, b_id=b, a_type="dcim.interface", b_type=b_type)


def _plan(links=(), cables=(), *, mode="add_only", scope=RUN_DEVICES, reported=(), owned=()):
    return plan_cables(
        links=list(links),
        cables=list(cables),
        mode=mode,
        sync_scope=scope,
        reported_ports=set(reported) | {p for link in links for p in (link.a_id, link.b_id)},
        sync_ports=set(owned),
    )


def test_a_missing_cable_is_created():
    plan = _plan([Link("a1", "b1")])

    assert plan.create == [Link("a1", "b1")]
    assert plan.delete == []


def test_a_link_reported_by_both_ends_is_counted_once():
    plan = _plan([Link("a1", "b1"), Link("b1", "a1")])

    assert len(plan.create) == 1


def test_an_existing_cable_is_kept_whatever_its_direction():
    plan = _plan([Link("a1", "b1")], [_cable("c1", "b1", "a1")], mode="replace")

    assert plan.keep == [Link("a1", "b1")]
    assert plan.create == []
    assert plan.delete == []


def test_add_only_skips_an_occupied_port():
    plan = _plan([Link("a1", "b1")], [_cable("c1", "a1", "z1")])

    assert plan.create == []
    assert plan.delete == []
    assert plan.skip == [(Link("a1", "b1"), "port_already_cabled")]


def test_replace_removes_the_cables_on_both_ports():
    cables = [_cable("c1", "a1", "z1"), _cable("c2", "y1", "b1"), _cable("c3", "a2", "z2")]

    plan = _plan([Link("a1", "b1")], cables, mode="replace", owned={"a1", "a2"})

    assert sorted(c.id for c in plan.delete) == ["c1", "c2"]
    assert plan.create == [Link("a1", "b1")]


def test_replace_leaves_a_cable_that_is_not_between_interfaces():
    cables = [_cable("c1", "a1", "t1", b_type="circuits.circuittermination")]

    plan = _plan([Link("a1", "b1")], cables, mode="replace")

    assert plan.delete == []
    assert plan.create == []
    assert plan.skip == [(Link("a1", "b1"), "occupied_by_other_cable")]


def test_two_neighbors_on_one_port_skip_every_link_on_it():
    plan = _plan([Link("a1", "b1"), Link("a1", "c1")], [_cable("c1", "a1", "z1")], mode="replace")

    assert plan.create == []
    assert plan.delete == []
    assert {reason for _, reason in plan.skip} == {"several_neighbors"}


def test_sync_deletes_an_unreported_cable_between_run_devices():
    plan = _plan([], [_cable("c1", "a1", "b1")], mode="sync", owned={"a1", "b1"})

    assert [c.id for c in plan.delete] == ["c1"]


def test_sync_run_scope_keeps_a_cable_to_a_device_outside_the_run():
    plan = _plan([], [_cable("c1", "a1", "z1")], mode="sync", owned={"a1"})

    assert plan.delete == []


def test_sync_all_scope_deletes_a_cable_to_a_device_outside_the_run():
    plan = _plan([], [_cable("c1", "z1", "a1")], mode="sync", scope=ALL_CABLES, owned={"a1"})

    assert [c.id for c in plan.delete] == ["c1"]


def test_sync_keeps_a_cable_on_a_reported_port():
    plan = _plan(
        [], [_cable("c1", "a1", "z1")], mode="sync", scope=ALL_CABLES, owned={"a1"}, reported={"a1"}
    )

    assert plan.delete == []


def test_sync_never_deletes_a_cable_to_something_else_than_an_interface():
    cables = [_cable("c1", "a1", "t1", b_type="circuits.circuittermination")]

    plan = _plan([], cables, mode="sync", scope=ALL_CABLES, owned={"a1"})

    assert plan.delete == []


def test_only_sync_deletes_unreported_cables():
    for mode in ("add_only", "replace"):
        plan = _plan([], [_cable("c1", "a1", "b1")], mode=mode, owned={"a1", "b1"})

        assert plan.delete == []


def test_a_cable_listed_by_two_devices_is_deleted_once():
    cable = _cable("c1", "a1", "b1")

    plan = _plan([], [cable, cable], mode="sync", owned={"a1", "b1"})

    assert len(plan.delete) == 1

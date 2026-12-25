"""Nautobot writes through the real steps: create, update and look up a device.

Linear workflows through ``StepRunner.execute_all`` against the lab Nautobot. Every device a test
creates is called ``itest-<uuid>`` and is deleted in ``finally``; the three lab devices are never
changed. What a step did is checked in Nautobot (REST), not in the step's own answer.
"""

from __future__ import annotations

import pytest

import core.database as db_mod
from core.config import settings
from repositories.run_repository import RunRepository
from services.execution.step_runner import StepRunner
from tests.integration.helpers import nautobot_rest
from tests.integration.helpers.aio import run as arun
from tests.integration.helpers.faults import ListDevice, list_config
from tests.integration.helpers.workflows import build_linear_workflow, edge, make_run, node

pytestmark = [
    pytest.mark.integration,
    pytest.mark.mutations,
    pytest.mark.usefixtures("require_postgres", "require_nautobot", "clean_tables"),
]

# Values the lab Nautobot already has (the three lab devices use them).
LAB_VALUES = {
    "role": "Network",
    "status": "Active",
    "location": "CityA",
    "device_type": "networkA",
    "platform": "cisco_ios",
}


@pytest.fixture(autouse=True)
def _artifacts_under_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_directory", tmp_path)


def _fields(**values: str) -> dict[str, dict]:
    return {key: {"enabled": True, "value": value} for key, value in values.items()}


def _list_node(*names: str):
    devices = tuple(ListDevice(n, f"192.0.2.{i + 10}") for i, n in enumerate(names))
    return node("list", "get-from-list", list_config(*devices))


def _execute(admin_user, nodes, edges) -> dict:
    """Run the workflow; the result rows by node id."""
    with db_mod.SessionLocal() as session:
        wf = build_linear_workflow(session, creator_id=admin_user.id, nodes=nodes, edges=edges)
        run = make_run(session, workflow=wf, triggered_by_id=admin_user.id)

        async def _body():
            runner = StepRunner(session)
            try:
                return await runner.execute_all(run=run, workflow=wf)
            finally:
                await runner.close_device_sessions()

        arun(_body())
        return {r.step_node_id: r for r in RunRepository(session).get_step_results_for_run(run.id)}


def _names(result, handle: str) -> set[str]:
    outcome = (result.output or {}).get("outcomes", {}).get(handle) or {}
    return {d["name"] for d in outcome.get("devices", {}).values()}


def _errors(result, handle: str) -> dict[str, list[dict]]:
    outcome = (result.output or {}).get("outcomes", {}).get(handle) or {}
    return {d["name"]: d["errors"] for d in outcome.get("devices", {}).values()}


def _add_node(source: str, name: str, **extra) -> dict:
    return node(
        "add",
        "add-to-nautobot",
        {
            "nautobot_source_id": source,
            "add_prefix": False,
            "refresh_attributes_after_create": False,
            "device_fields": _fields(name="{device.name}", **{**LAB_VALUES, **extra}),
        },
    )


def _exists_node(node_id: str, source: str) -> dict:
    return node(node_id, "exists-in-nautobot", {"nautobot_source_id": source})


def test_a_device_is_created_found_updated_and_gone_after_cleanup(
    admin_user, nautobot_source, nautobot_app
) -> None:
    name = nautobot_rest.new_device_name()
    with nautobot_rest.cleanup_devices(name):
        results = _execute(
            admin_user,
            [
                _list_node(name),
                _exists_node("before", nautobot_source),
                _add_node(nautobot_source, name, serial="ITEST-CREATED"),
                _exists_node("after", nautobot_source),
                node(
                    "update",
                    "update-nautobot-device",
                    {
                        "nautobot_source_id": nautobot_source,
                        "update_fields": _fields(serial="ITEST-UPDATED"),
                    },
                ),
            ],
            [
                edge("list", "before"),
                edge("before", "add", source_handle="non_existing"),
                edge("add", "after"),
                edge("after", "update", source_handle="exists"),
            ],
        )

        assert _names(results["before"], "non_existing") == {name}
        assert _names(results["before"], "exists") == set()
        assert _names(results["add"], "success") == {name}
        assert _names(results["after"], "exists") == {name}
        assert _names(results["update"], "success") == {name}

        created = nautobot_rest.device(name)
        assert created is not None
        assert created["serial"] == "ITEST-UPDATED", "the update overwrote the created value"
        assert created["status"]["name"] == LAB_VALUES["status"]
        assert created["role"]["name"] == LAB_VALUES["role"]
        assert created["location"]["name"] == LAB_VALUES["location"]
        assert created["device_type"]["model"] == LAB_VALUES["device_type"]

    assert nautobot_rest.device(name) is None, "the cleanup removed the device"


def test_a_dry_run_creates_nothing(admin_user, nautobot_source, nautobot_app) -> None:
    name = nautobot_rest.new_device_name()
    add = _add_node(nautobot_source, name)
    add["data"]["pluginConfig"]["dry_run"] = True
    with nautobot_rest.cleanup_devices(name):
        results = _execute(admin_user, [_list_node(name), add], [edge("list", "add")])

        assert results["add"].status == "success"
        assert _names(results["add"], "success") == {name}
        (device,) = (results["add"].output or {})["outcomes"]["success"]["devices"].values()
        assert device["dry_run_results"]["add"] == {
            "validated": True,
            "would_create_device": name,
            "would_create_interfaces": [],
        }
        assert nautobot_rest.device(name) is None


def test_a_value_nautobot_does_not_know_fails_that_device_and_creates_nothing(
    admin_user, nautobot_source, nautobot_app
) -> None:
    name = nautobot_rest.new_device_name()
    with nautobot_rest.cleanup_devices(name):
        results = _execute(
            admin_user,
            [_list_node(name), _add_node(nautobot_source, name, location="itest-no-such-location")],
            [edge("list", "add")],
        )

        assert results["add"].status == "failed"
        assert _names(results["add"], "success") == set()
        assert _names(results["add"], "failure") == {name}
        (error,) = _errors(results["add"], "failure")[name]
        assert "itest-no-such-location" in error["message"]
        assert nautobot_rest.device(name) is None, "a refused create leaves nothing behind"


def test_updating_devices_where_one_does_not_exist_fails_only_that_one(
    admin_user, nautobot_source, nautobot_app
) -> None:
    first, second, ghost = (nautobot_rest.new_device_name() for _ in range(3))
    with nautobot_rest.cleanup_devices(first, second):
        _execute(
            admin_user,
            [_list_node(first, second), _add_node(nautobot_source, "unused")],
            [edge("list", "add")],
        )
        results = _execute(
            admin_user,
            [
                _list_node(first, second, ghost),
                node(
                    "update",
                    "update-nautobot-device",
                    {
                        "nautobot_source_id": nautobot_source,
                        "update_fields": _fields(serial="ITEST-MIXED"),
                    },
                ),
            ],
            [edge("list", "update")],
        )

        assert results["update"].status == "partial"
        assert _names(results["update"], "success") == {first, second}
        assert _names(results["update"], "failure") == {ghost}
        (error,) = _errors(results["update"], "failure")[ghost]
        assert error["code"] == "not_found"
        assert nautobot_rest.device(first)["serial"] == "ITEST-MIXED"
        assert nautobot_rest.device(second)["serial"] == "ITEST-MIXED"
        assert nautobot_rest.device(ghost) is None, "an update never creates a device"


# --------------------------------------------------------------------------- #
# Interfaces and IP addresses. Nautobot 3.3 refuses to edit an IP address
# assignment, so an update has to delete it and create a new one.
# --------------------------------------------------------------------------- #
_TEST_PREFIX = "198.51.100.0/24"  # TEST-NET-2, inside scratch namespaces only
_FIRST_IP, _SECOND_IP = "198.51.100.10/24", "198.51.100.20/24"


def _interface(name: str, **extra) -> dict:
    return {"name": name, "type": "1000base-t", "status": "Active", **extra}


def _assignments(device_name: str, interface_name: str) -> list[dict]:
    (interface,) = [
        row
        for row in nautobot_rest.get("/dcim/interfaces/", device=device_name)
        if row["name"] == interface_name
    ]
    return nautobot_rest.get("/ipam/ip-address-to-interface/", interface=interface["id"])


def _host_of_primary(device_name: str) -> str | None:
    primary = (nautobot_rest.device(device_name) or {}).get("primary_ip4")
    return primary["address"] if primary else None


def test_interface_addresses_are_replaced_added_and_moved_to_another_namespace(
    admin_user, nautobot_source, nautobot_app
) -> None:
    name = nautobot_rest.new_device_name()
    with (
        nautobot_rest.scratch_namespaces(_TEST_PREFIX) as namespaces,
        nautobot_rest.cleanup_devices(name),
    ):
        (home, _, home_prefix), (other, _, other_prefix) = namespaces
        first = _interface("Ethernet1", ip_address=_FIRST_IP, namespace=home, is_primary_ipv4=True)

        add = _add_node(nautobot_source, name)
        add["data"]["pluginConfig"]["interfaces"] = [first, _interface("Ethernet2")]
        results = _execute(admin_user, [_list_node(name), add], [edge("list", "add")])
        assert _names(results["add"], "success") == {name}
        (created,) = _assignments(name, "Ethernet1")
        assert _host_of_primary(name) == _FIRST_IP

        update = node(
            "update",
            "update-nautobot-device",
            {
                "nautobot_source_id": nautobot_source,
                "update_fields": {},
                "interfaces": [first],
                "add_prefix": False,
            },
        )
        previous = created
        for _ in range(2):
            results = _execute(admin_user, [_list_node(name), update], [edge("list", "update")])
            assert _names(results["update"], "success") == {name}
            (current,) = _assignments(name, "Ethernet1")
            assert current["id"] != previous["id"], "the assignment was deleted and recreated"
            assert current["ip_address"]["id"] == created["ip_address"]["id"]
            assert _host_of_primary(name) == _FIRST_IP, "the primary IP was set again"
            previous = current

        add_ip = node(
            "add-ip",
            "add-ip-to-nautobot",
            {
                "nautobot_source_id": nautobot_source,
                "ip_address": _SECOND_IP,
                "namespace": home,
                "interface_name": "Ethernet2",
                # Without it the step fails here: it promises attributes and writes none.
                "result_attribute": "custom.ip_id",
            },
        )
        for _ in range(2):
            results = _execute(admin_user, [_list_node(name), add_ip], [edge("list", "add-ip")])
            assert _names(results["add-ip"], "success") == {name}
            (second,) = _assignments(name, "Ethernet2")

        ip_id = second["ip_address"]["id"]
        move = node(
            "move",
            "update-nautobot-ip",
            {"nautobot_source_id": nautobot_source, "ip_id": ip_id, "namespace": other},
        )
        for _ in range(2):
            results = _execute(admin_user, [_list_node(name), move], [edge("list", "move")])
            assert _names(results["move"], "success") == {name}
            (address,) = nautobot_rest.get("/ipam/ip-addresses/", id=ip_id)
            assert address["parent"]["id"] == other_prefix != home_prefix
        (moved,) = _assignments(name, "Ethernet2")
        assert moved["id"] == second["id"], "moving an address keeps its assignment"

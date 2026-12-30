"""update-nautobot-cable against a fake Nautobot (real resolver, manager and planner)."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest

from services.nautobot.common.exceptions import NautobotAPIError, NautobotNotFoundError
from tests.unit._step_helpers import (
    FakeNautobotGraphQL,
    call_step,
    make_context,
    make_device,
    patch_object_session,
)
from workflow_steps.common.nautobot_step import NautobotBinding
from workflow_steps.update_nautobot_cable.executor import execute

_EXECUTOR = "workflow_steps.update_nautobot_cable.executor"
_PATH = "parsed.cdp.neighbors"
_ADDRESSES = {"sw1": "10.0.0.1", "sw2": "10.0.0.2", "srv1": "10.0.0.3"}
_DEVICES = [{"id": f"dev-{n}", "name": n, "primary_ip4": a} for n, a in _ADDRESSES.items()]


class FakeNautobot(FakeNautobotGraphQL):
    def __init__(self, cables: list[tuple[str, str]] = ()) -> None:
        super().__init__(_DEVICES)
        self.interfaces = {
            d["id"]: [
                {
                    "id": f"{d['name']}-{n}",
                    "name": f"GigabitEthernet0/{n}",
                    "type": {"value": "1000base-t"},
                }
                for n in (1, 2)
            ]
            for d in _DEVICES
        }
        self.cables = [self._cable(f"c{i}", a, b) for i, (a, b) in enumerate(cables)]
        self.writes: list[tuple[str, str]] = []
        self.fail_method = ""

    @staticmethod
    def _cable(cable_id: str, a: str, b: str) -> dict[str, str]:
        return {
            "id": cable_id,
            "termination_a_type": "dcim.interface",
            "termination_a_id": a,
            "termination_b_type": "dcim.interface",
            "termination_b_id": b,
        }

    def pairs(self) -> set[frozenset[str]]:
        return {frozenset((c["termination_a_id"], c["termination_b_id"])) for c in self.cables}

    async def rest_request(
        self, endpoint: str, method: str = "GET", data: Any = None
    ) -> dict[str, Any]:
        if method == self.fail_method:
            raise NautobotAPIError("refused")
        parts = urlsplit(endpoint)
        if method == "POST":
            self.writes.append(("POST", data["termination_a_id"]))
            self.cables.append(
                self._cable("new", data["termination_a_id"], data["termination_b_id"])
            )
            return {}
        if method == "DELETE":
            cable_id = parts.path.rstrip("/").rsplit("/", 1)[1]
            self.writes.append(("DELETE", cable_id))
            self.cables = [c for c in self.cables if c["id"] != cable_id]
            return {}
        if parts.path.startswith("extras/statuses"):
            return {"results": [{"id": "status-1", "name": "Connected"}]}
        (device_id,) = parse_qs(parts.query)["device_id"]
        if parts.path.startswith("dcim/interfaces"):
            return {"results": self.interfaces[device_id]}
        ports = {row["id"] for row in self.interfaces[device_id]}
        return {
            "results": [
                c for c in self.cables if ports & {c["termination_a_id"], c["termination_b_id"]}
            ]
        }


def _row(local: int, neighbor: str, remote: int) -> dict[str, str]:
    return {
        "local_interface": f"Gig 0/{local}",
        "neighbor_name": f"{neighbor}.example.com",
        "neighbor_interface": f"GigabitEthernet0/{remote}",
        "mgmt_address": _ADDRESSES.get(neighbor, ""),
    }


def _device(name: str, rows: Any):
    return make_device(f"dev-{name}", name=name, parsed={"cdp": {"neighbors": rows}})


async def _run(nautobot: FakeNautobot, devices, **config: Any):
    binding = NautobotBinding(credentials=None, service=nautobot, client=nautobot)
    with patch(f"{_EXECUTOR}.bind_nautobot", return_value=binding), patch_object_session():
        outcomes = await call_step(
            execute,
            {"nautobot_source_id": "s", "neighbors_path": _PATH, "dry_run": False, **config},
            make_context(devices),
        )
    return {outcome.name: outcome.context for outcome in outcomes}


@pytest.mark.asyncio
async def test_a_link_both_ends_report_becomes_one_cable():
    nautobot = FakeNautobot()

    result = await _run(
        nautobot,
        [_device("sw1", [_row(1, "sw2", 2)]), _device("sw2", [_row(2, "sw1", 1)])],
    )

    assert nautobot.pairs() == {frozenset(("sw1-1", "sw2-2"))}
    assert len(nautobot.writes) == 1
    assert set(result["success"].devices) == {"dev-sw1", "dev-sw2"}
    assert result["success"].metadata["node-1.update_cable_counts"]["created"] == 1


@pytest.mark.asyncio
async def test_dry_run_is_the_default_and_writes_nothing():
    nautobot = FakeNautobot([("sw1-1", "srv1-1")])

    result = await _run(
        nautobot, [_device("sw1", [_row(1, "sw2", 1)])], mode="replace", dry_run=None
    )

    report = result["success"].devices["dev-sw1"].dry_run_results["node-1"]
    assert nautobot.writes == []
    assert len(report["created"]) == 1
    assert len(report["deleted"]) == 1


@pytest.mark.asyncio
async def test_replace_deletes_before_it_creates():
    nautobot = FakeNautobot([("sw1-1", "srv1-1")])

    await _run(nautobot, [_device("sw1", [_row(1, "sw2", 1)])], mode="replace")

    assert [method for method, _ in nautobot.writes] == ["DELETE", "POST"]
    assert nautobot.pairs() == {frozenset(("sw1-1", "sw2-1"))}


@pytest.mark.asyncio
@pytest.mark.parametrize(("scope", "left"), [("run_devices", 1), ("all_cables", 0)])
async def test_sync_scope_decides_about_a_cable_to_a_device_outside_the_run(scope, left):
    nautobot = FakeNautobot([("sw1-2", "srv1-1")])

    await _run(nautobot, [_device("sw1", [_row(1, "sw2", 1)])], mode="sync", sync_scope=scope)

    assert frozenset(("sw1-1", "sw2-1")) in nautobot.pairs()
    assert len(nautobot.pairs()) == 1 + left


@pytest.mark.asyncio
@pytest.mark.parametrize("output", [[], "% Invalid input detected", None])
async def test_sync_deletes_nothing_without_a_neighbor_table(output):
    nautobot = FakeNautobot([("sw1-1", "sw2-1")])

    await _run(
        nautobot,
        [_device("sw1", output), _device("sw2", [_row(2, "srv1", 2)])],
        mode="sync",
    )

    assert frozenset(("sw1-1", "sw2-1")) in nautobot.pairs()


@pytest.mark.asyncio
async def test_a_device_without_a_table_leaves_through_failure():
    result = await _run(FakeNautobot(), [_device("sw1", "garbage")])

    assert set(result["failure"].devices) == {"dev-sw1"}
    assert result["success"].devices == {}


@pytest.mark.asyncio
async def test_an_unknown_local_interface_stops_sync_deletes_on_the_device():
    nautobot = FakeNautobot([("sw1-2", "sw2-2")])
    rows = [{**_row(1, "sw2", 1), "local_interface": "TenGigabitEthernet9/9"}]

    await _run(nautobot, [_device("sw1", rows)], mode="sync", sync_scope="all_cables")

    assert nautobot.writes == []


@pytest.mark.asyncio
async def test_an_unknown_neighbor_is_reported_and_the_cable_stays():
    nautobot = FakeNautobot([("sw1-1", "srv1-1")])

    result = await _run(
        nautobot,
        [_device("sw1", [_row(1, "phone", 1)])],
        mode="sync",
        sync_scope="all_cables",
    )

    report = result["success"].devices["dev-sw1"].parsed["node-1"]["cables"]
    assert nautobot.writes == []
    assert report["skipped"][0]["reason"] == "neighbor_not_found"


@pytest.mark.asyncio
async def test_a_refused_delete_blocks_the_new_cable_and_fails_the_device():
    nautobot = FakeNautobot([("sw1-1", "srv1-1")])
    nautobot.fail_method = "DELETE"

    result = await _run(nautobot, [_device("sw1", [_row(1, "sw2", 1)])], mode="replace")

    assert set(result["failure"].devices) == {"dev-sw1"}
    assert nautobot.writes == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "config",
    [{"neighbors_path": ""}, {"mode": "wipe"}, {"sync_scope": "everything"}],
)
async def test_bad_config_raises_even_without_devices(config):
    with pytest.raises(ValueError):
        await _run(FakeNautobot(), [], **config)


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize(
    ("change", "missing"),
    [
        ({"neighbor_interface": "Uni Eth 0/1"}, "'Uni Eth 0/1' on 'sw2.example.com'"),
        ({"local_interface": "Eth 9/9"}, "'Eth 9/9' on 'sw1'"),
    ],
)
async def test_a_missing_interface_fails_the_device_and_is_logged(change, missing, dry_run, caplog):
    nautobot = FakeNautobot()
    rows = [{**_row(1, "sw2", 1), **change}, _row(2, "sw2", 2)]

    result = await _run(nautobot, [_device("sw1", rows)], dry_run=dry_run)

    (error,) = result["failure"].devices["dev-sw1"].errors
    assert error.code == "interface_not_found"
    assert missing in error.message
    assert missing in caplog.text
    # The other link of the device is still handled.
    assert result["failure"].metadata["node-1.update_cable_counts"]["created"] == 1
    assert len(nautobot.writes) == (0 if dry_run else 1)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rows",
    [[], [{**_row(2, "sw2", 2), "local_interface": "TenGigabitEthernet9/9"}]],
    ids=["empty_table", "unknown_local_interface"],
)
async def test_sync_all_cables_keeps_the_cables_of_an_incomplete_device(rows):
    nautobot = FakeNautobot([("sw1-2", "sw2-1")])

    await _run(
        nautobot,
        [_device("sw1", rows), _device("sw2", [_row(2, "srv1", 2)])],
        mode="sync",
        sync_scope="all_cables",
    )

    assert frozenset(("sw1-2", "sw2-1")) in nautobot.pairs()
    assert [method for method, _ in nautobot.writes] == ["POST"]


@pytest.mark.asyncio
async def test_sync_deletes_nothing_when_the_ports_of_a_run_device_are_unknown():
    nautobot = FakeNautobot([("sw1-2", "sw2-2")])
    del nautobot.interfaces["dev-sw1"]  # listing them raises

    await _run(
        nautobot,
        [_device("sw1", []), _device("sw2", [_row(1, "srv1", 1)])],
        mode="sync",
        sync_scope="all_cables",
    )

    assert frozenset(("sw1-2", "sw2-2")) in nautobot.pairs()


@pytest.mark.asyncio
@pytest.mark.parametrize("address", ["", "10.0.0.3"], ids=["no_address", "other_address"])
async def test_a_short_name_match_needs_the_management_address(address):
    nautobot = FakeNautobot()
    rows = [{**_row(1, "sw2", 1), "mgmt_address": address}]

    result = await _run(nautobot, [_device("sw1", rows)])

    report = result["success"].devices["dev-sw1"].parsed["node-1"]["cables"]
    assert nautobot.writes == []
    assert report["skipped"][0]["reason"] == "neighbor_name_not_confirmed"


@pytest.mark.asyncio
async def test_a_full_name_match_needs_no_address():
    nautobot = FakeNautobot()
    rows = [{**_row(1, "sw2", 1), "neighbor_name": "SW2(FOC123)", "mgmt_address": ""}]

    await _run(nautobot, [_device("sw1", rows)])

    assert nautobot.pairs() == {frozenset(("sw1-1", "sw2-1"))}


@pytest.mark.asyncio
async def test_an_unknown_name_falls_back_to_the_primary_address():
    nautobot = FakeNautobot()
    rows = [{**_row(1, "sw2", 1), "neighbor_name": "renamed.example.com"}]

    await _run(nautobot, [_device("sw1", rows)])

    assert nautobot.pairs() == {frozenset(("sw1-1", "sw2-1"))}


@pytest.mark.asyncio
async def test_an_ambiguous_neighbor_is_skipped():
    nautobot = FakeNautobot()
    nautobot.devices.append({"id": "dev-twin", "name": "SW2"})

    result = await _run(nautobot, [_device("sw1", [_row(1, "sw2", 1)])])

    report = result["success"].devices["dev-sw1"].parsed["node-1"]["cables"]
    assert report["skipped"][0]["reason"] == "neighbor_ambiguous"


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["virtual", "lag"])
async def test_an_interface_that_takes_no_cable_is_skipped(kind):
    nautobot = FakeNautobot()
    nautobot.interfaces["dev-sw2"][0]["type"] = {"value": kind}

    result = await _run(nautobot, [_device("sw1", [_row(1, "sw2", 1)])])

    report = result["success"].devices["dev-sw1"].parsed["node-1"]["cables"]
    assert nautobot.writes == []
    assert report["skipped"][0]["reason"] == "interface_not_cableable"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "value",
    [{"parsed": [_row(1, "sw2", 1)], "error": None}, json.dumps([_row(1, "sw2", 1)])],
    ids=["run_command_wrapper", "json_text"],
)
async def test_other_shapes_of_a_neighbor_table_are_read(value):
    nautobot = FakeNautobot()

    await _run(nautobot, [_device("sw1", value)])

    assert nautobot.pairs() == {frozenset(("sw1-1", "sw2-1"))}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "value",
    [
        {"parsed": None, "error": "no template"},
        {"neighbor_name": "sw2"},
        [{"interface": "Gi0/1"}],
    ],
    ids=["failed_parse", "single_dict", "not_a_neighbor_list"],
)
async def test_something_else_than_a_neighbor_list_is_refused(value):
    result = await _run(FakeNautobot(), [_device("sw1", value)])

    (error,) = result["failure"].devices["dev-sw1"].errors
    assert error.code == "valueerror"
    assert _PATH in error.message


@pytest.mark.asyncio
async def test_a_device_that_nautobot_does_not_have_fails():
    result = await _run(FakeNautobot(), [_device("ghost", [])])

    (error,) = result["failure"].devices["dev-ghost"].errors
    assert error.code == "not_found"


@pytest.mark.asyncio
async def test_no_devices_is_a_no_op():
    assert set(await _run(FakeNautobot(), [])) == {"success"}


@pytest.mark.asyncio
async def test_a_refused_create_of_an_existing_cable_counts_as_kept():
    class Raced(FakeNautobot):
        async def rest_request(self, endpoint, method="GET", data=None):
            if method == "POST":
                self.cables.append(self._cable("other", "sw1-1", "sw2-1"))
                raise NautobotAPIError("already cabled")
            return await super().rest_request(endpoint, method, data)

    result = await _run(Raced(), [_device("sw1", [_row(1, "sw2", 1)])])

    counts = result["success"].metadata["node-1.update_cable_counts"]
    assert (counts["kept"], counts["failed"]) == (1, 0)


@pytest.mark.asyncio
async def test_a_refused_create_fails_the_device():
    nautobot = FakeNautobot()
    nautobot.fail_method = "POST"

    result = await _run(nautobot, [_device("sw1", [_row(1, "sw2", 1)])])

    (error,) = result["failure"].devices["dev-sw1"].errors
    assert error.code == "cable_write_failed"


@pytest.mark.asyncio
async def test_a_cable_that_is_already_gone_does_not_block_the_new_one():
    class Gone(FakeNautobot):
        async def rest_request(self, endpoint, method="GET", data=None):
            if method == "DELETE":
                raise NautobotNotFoundError("gone")
            return await super().rest_request(endpoint, method, data)

    nautobot = Gone([("sw1-1", "srv1-1")])

    result = await _run(nautobot, [_device("sw1", [_row(1, "sw2", 1)])], mode="replace")

    assert set(result) == {"success"}
    assert [method for method, _ in nautobot.writes] == ["POST"]


def _termination(port: str) -> dict[str, str]:
    return {"id": port, "object_type": "dcim.interface"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "row", "reason"),
    [
        ("replace", _row(2, "sw2", 2), "occupied_by_other_cable"),
        ("add_only", _row(2, "sw2", 2), "port_already_cabled"),
    ],
)
async def test_a_breakout_cable_on_a_later_connector_is_never_touched(mode, row, reason):
    nautobot = FakeNautobot([("sw1-1", "srv1-1")])
    nautobot.cables[0]["terminations"] = {
        "a1": _termination("sw1-1"),
        "b1": _termination("srv1-1"),
        "b2": _termination("sw2-2"),
    }

    result = await _run(nautobot, [_device("sw1", [row])], mode=mode)

    report = result["success"].devices["dev-sw1"].parsed["node-1"]["cables"]
    assert nautobot.writes == []
    assert report["skipped"][0]["reason"] == reason


@pytest.mark.asyncio
async def test_sync_never_deletes_a_breakout_cable():
    nautobot = FakeNautobot([("sw1-2", "srv1-1")])
    nautobot.cables[0]["terminations"] = {
        "a1": _termination("sw1-2"),
        "b1": _termination("srv1-1"),
        "b2": None,
    }

    await _run(
        nautobot, [_device("sw1", [_row(1, "sw2", 1)])], mode="sync", sync_scope="all_cables"
    )

    assert [method for method, _ in nautobot.writes] == ["POST"]

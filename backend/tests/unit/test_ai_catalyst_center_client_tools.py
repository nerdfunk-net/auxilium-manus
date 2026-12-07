"""find_catalyst_center_client: the live client lookup (gates, keys, sources, scan budget)."""

from __future__ import annotations

import json
from typing import Any

from _ai_helpers import (
    SHARE_ALL,
    SHARE_BASIC,
    SHARE_NOTHING,
    FakeControllerReader,
    call_tool,
    catalyst_source,
    output_json,
    toolbox,
)

from models.catalyst_center_facts import CatalystCenterClient, CatalystCenterClientLookup
from services.ai_assistant.catalyst_center_reader import (
    BUDGET,
    CatalystAccessError,
    CatalystNotConfiguredError,
    CatalystSource,
)
from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.tools.base import ToolOutput
from services.ai_assistant.tools.catalyst_center_client_tools import (
    COST_CLIENT_SCAN,
    build_catalyst_center_client_tools,
)
from services.ai_assistant.tools.catalyst_center_tools import CATALYST_READER_KEY
from services.ai_assistant.tools.playbook_tools import known_general_tool_names
from services.catalyst_center.common.exceptions import (
    CatalystCenterAPIError,
    CatalystCenterValidationError,
)

PC = CatalystCenterClient(
    mac_address="aa:bb:cc:dd:ee:01",
    ip_addresses=("192.168.180.2",),
    hostname="pc1.example.net",
    client_type="Wired",
    vlan="180",
    port="GigabitEthernet1/0/3",
    connected_device_id="sw-1",
    connected_device_name="sw1",
)
PHONE = CatalystCenterClient(
    mac_address="aa:bb:cc:dd:ee:02",
    ip_addresses=("10.0.9.7",),
    hostname="phone7",
    client_type="Wireless",
    ssid="corp",
    site="Global/EU/Berlin/B1",
    connected_device_name="ap1",
)


class FakeClients:
    """What ``CatalystCenterClientDataService.find_clients`` offers, over canned lookups."""

    def __init__(
        self,
        lookups: dict[str, CatalystCenterClientLookup] | None = None,
        error: Exception | None = None,
        scan: bool = False,
    ) -> None:
        self.lookups = lookups or {}
        self.error, self.scan, self.asked = error, scan, []

    async def find_clients(self, key, value, *, before_scan=None):
        self.asked.append((key, value))
        if self.error:
            raise self.error
        if self.scan and before_scan is not None:
            await before_scan()
        return self.lookups.get(f"{key}:{value}", CatalystCenterClientLookup())


def _found(*clients: CatalystCenterClient, **kw: Any) -> CatalystCenterClientLookup:
    return CatalystCenterClientLookup(clients=clients, **kw)


class FakeReader(FakeControllerReader):
    def __init__(self, *clients: FakeClients, error=None, **kw: Any) -> None:
        super().__init__(budget=BUDGET, error=error, **kw)
        self.clients = clients or (FakeClients({"ip_address:192.168.180.2": _found(PC)}),)

    def canned(self) -> tuple[CatalystSource, ...]:
        return tuple(
            catalyst_source(f"dnac{i}", clients=c) for i, c in enumerate(self.clients, start=1)
        )


def _find(reader: Any, sharing: SharingPolicy = SHARE_ALL, **tool_input: Any) -> ToolOutput:
    box = toolbox(
        build_catalyst_center_client_tools(), {CATALYST_READER_KEY: reader}, sharing=sharing
    )
    return call_tool(box, "find_catalyst_center_client", **tool_input)


def test_a_wired_client_is_found_by_ip_with_switch_and_port() -> None:
    reader = FakeReader()
    out = output_json(_find(reader, address="192.168.180.2"))

    (match,) = out["matches"]
    assert out["live"] is True and out["window_minutes"] == 30
    assert match["source_id"] == "dnac1" and match["connected_device_name"] == "sw1"
    assert match["port"] == "GigabitEthernet1/0/3" and match["vlan"] == "180"
    assert match["mac_address"] == "aa:bb:cc:dd:ee:01" and match["client_type"] == "Wired"
    assert reader.clients[0].asked == [("ip_address", "192.168.180.2")]


def test_a_wireless_client_shows_ap_and_ssid_and_no_port() -> None:
    clients = FakeClients({"mac_address:aabb.ccdd.ee02": _found(PHONE)})
    (match,) = output_json(_find(FakeReader(clients), address="aabb.ccdd.ee02"))["matches"]

    assert match["ssid"] == "corp" and match["connected_device_name"] == "ap1"
    assert match["site"] == "Global/EU/Berlin/B1" and "port" not in match


def test_a_hostname_is_looked_up_as_such() -> None:
    reader = FakeReader(FakeClients({"hostname:pc1": _found(PC)}))
    out = output_json(_find(reader, address="pc1"))

    assert out["matches"][0]["hostname"] == "pc1.example.net"
    assert reader.clients[0].asked == [("hostname", "pc1")]


def test_twelve_hex_digits_try_the_mac_then_the_hostname() -> None:
    clients = FakeClients({"hostname:aabbccddee01": _found(PC)})
    out = output_json(_find(FakeReader(clients), address="aabbccddee01"))

    assert clients.asked == [("mac_address", "aabbccddee01"), ("hostname", "aabbccddee01")]
    assert len(out["matches"]) == 1


def test_no_client_is_an_answer_not_an_error() -> None:
    out = _find(FakeReader(FakeClients()), address="10.9.9.9")
    data = output_json(out)

    assert not out.is_error and data["matches"] == []
    assert "not proof" in data["message"] and "find_client" in data["message"]


def test_every_source_is_asked_and_a_failing_one_is_a_fixed_sentence() -> None:
    good = FakeClients({"ip_address:192.168.180.2": _found(PC)})
    bad = FakeClients(error=CatalystCenterAPIError("secret https://dnac/x"))
    out = output_json(_find(FakeReader(good, bad), address="192.168.180.2"))

    assert [m["source_id"] for m in out["matches"]] == ["dnac1"]
    assert out["source_errors"][0]["source_id"] == "dnac2"
    assert "secret" not in json.dumps(out)


def test_all_sources_failing_is_an_error_without_upstream_text() -> None:
    out = _find(FakeReader(FakeClients(error=CatalystCenterAPIError("secret"))), address="10.0.0.5")

    assert out.is_error and "secret" not in out.content and "dnac1" in out.content


def test_a_value_the_controller_rejects_is_one_fixed_sentence() -> None:
    reader = FakeReader(FakeClients(error=CatalystCenterValidationError("raw 400 body")))
    out = _find(reader, address="10.0.0.5")

    assert out.is_error and "rejected the lookup" in out.content and "raw 400" not in out.content


def test_both_data_switches_are_needed_before_any_request() -> None:
    reader = FakeReader()

    assert output_json(_find(reader, SHARE_NOTHING, address="10.0.0.5"))["not_shared"] == (
        "inventory_data"
    )
    assert output_json(_find(reader, SHARE_BASIC, address="10.0.0.5"))["not_shared"] == (
        "device_addresses"
    )
    assert reader.calls == 0 and reader.clients[0].asked == []


def test_withheld_fields_follow_the_switches() -> None:
    # Gated on both switches, so with both on every field of the client is shown.
    (match,) = output_json(_find(FakeReader(), address="192.168.180.2"))["matches"]
    assert {"mac_address", "ip_addresses", "hostname", "vlan"} <= set(match)


def test_bad_input_costs_nothing() -> None:
    reader = FakeReader()

    assert _find(reader, address="not an identifier!").is_error
    assert "IPv4" in _find(reader, address="fe80::1").content
    assert _find(reader, address="").is_error
    assert _find(reader).is_error  # address is required
    assert _find(reader, address="10.0.0.5", name="x").is_error  # no other keys
    assert reader.calls == 0


def test_a_scan_charges_the_extra_budget_and_says_it_searched_here() -> None:
    clients = FakeClients(
        {"ip_address:10.0.0.5": _found(PC, scanned=True, complete=False)}, scan=True
    )
    reader = FakeReader(clients)
    out = output_json(_find(reader, address="10.0.0.5"))

    assert reader.charged == [1, COST_CLIENT_SCAN]
    assert out["incomplete"] is True and "searched here" in out["note"]


def test_a_scan_the_budget_refuses_is_reported_per_source() -> None:
    class Refusing(FakeReader):
        async def charge(self, cost: int) -> bool:
            return False

    out = _find(Refusing(FakeClients(scan=True)), address="10.0.0.5")

    assert out.is_error and "budget" in out.content


def test_the_answer_is_capped_and_ordered() -> None:
    many = tuple(
        CatalystCenterClient(mac_address=f"aa:bb:cc:dd:ee:{i:02x}", hostname="h") for i in range(12)
    )
    out = output_json(_find(FakeReader(FakeClients({"hostname:h": _found(*many)})), address="h"))

    macs = [m["mac_address"] for m in out["matches"]]
    assert len(macs) == 10 and macs == sorted(macs) and out["has_more"] is True


def test_no_source_no_access_and_registration() -> None:
    assert (
        "No Cisco Catalyst Center source"
        in _find(FakeReader(error=CatalystNotConfiguredError()), address="10.0.0.5").content
    )
    assert (
        "cannot read Catalyst Center"
        in _find(FakeReader(error=CatalystAccessError()), address="10.0.0.5").content
    )
    assert "find_catalyst_center_client" in known_general_tool_names()


def test_ip_addresses_that_look_like_twelve_hex_digits_are_looked_up_as_addresses() -> None:
    reader = FakeReader(FakeClients({"ip_address:192.168.100.100": _found(PC)}))
    out = output_json(_find(reader, address="192.168.100.100"))

    assert reader.clients[0].asked == [("ip_address", "192.168.100.100")]
    assert len(out["matches"]) == 1
    for ipv6 in ("1111:2222:3333::", "::ffff:10.20.30.40"):
        refused = _find(reader, address=ipv6)
        assert refused.is_error and "IPv4" in refused.content, ipv6
    assert len(reader.clients[0].asked) == 1


def test_flags_of_every_attempt_are_kept_for_a_mac_then_hostname_lookup() -> None:
    class TwoAttempts(FakeClients):
        async def find_clients(self, key, value, *, before_scan=None):
            self.asked.append((key, value))
            if key == "mac_address":
                return CatalystCenterClientLookup(scanned=True, complete=False)
            return CatalystCenterClientLookup()

    out = output_json(_find(FakeReader(TwoAttempts()), address="aabbccddee01"))

    assert out["matches"] == [] and out["incomplete"] is True

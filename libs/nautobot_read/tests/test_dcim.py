import pytest

from nautobot_read.networks import InvalidInputError
from tests.conftest import (
    DEVICE_ROW,
    INTERFACE_ROWS,
    UUID_BER,
    UUID_DE,
    UUID_DEV1,
    UUID_DEV2,
    error_text,
    run,
)


async def test_list_devices_resolves_every_filter_to_a_canonical_value(ctx, nautobot):
    nautobot.list_rows["devices"] = [DEVICE_ROW]
    data = await run(
        ctx, "list_devices",
        location="germany", role="network", status="active", tag="LAB",
        device_type="NETWORKA", platform="cisco ios", name_contains="dev",
    )
    call = nautobot.page_calls[-1]
    assert call["root"] == "devices"
    assert call["filters"] == {
        "location": [UUID_DE], "role": ["Network"], "status": ["Active"], "tags": ["lab"],
        "device_type": ["networkA"], "platform": ["Cisco IOS"], "name__ic": ["dev"],
    }
    item = data["items"][0]
    assert item["name"] == "device-1" and item["role"] == "Network"
    assert item["device_type"] == "networkA" and item["manufacturer"] == "NetworkInc"
    assert item["location"] == "Germany → Berlin"
    assert item["primary_ip4"] == "10.0.0.2/24" and item["tags"] == ["lab"]
    assert data["applied_filters"]["location"] == "Germany"
    assert data["applied_filters"]["role"] == "Network"


async def test_list_devices_filters_by_tenant_and_shows_it(ctx, nautobot):
    nautobot.list_rows["devices"] = [
        {**DEVICE_ROW, "tenant": {"name": "Tenant-1"}},
        {**DEVICE_ROW, "tenant": None},
    ]
    data = await run(ctx, "list_devices", tenant="tenant-1")
    call = nautobot.page_calls[-1]
    assert call["filters"] == {"tenant": ["Tenant-1"]}
    assert "tenant { name }" in call["selection"]
    assert [item["tenant"] for item in data["items"]] == ["Tenant-1", None]
    assert data["applied_filters"] == {"tenant": "Tenant-1"}


async def test_list_devices_unknown_tenant_explains_what_exists(ctx, nautobot):
    text = await error_text(ctx, "list_devices", tenant="acme")
    assert "No tenant 'acme'" in text and "Available: Tenant-1, Tenant-2" in text
    assert nautobot.page_calls == []


async def test_list_devices_without_filters_sends_none(ctx, nautobot):
    await run(ctx, "list_devices")
    assert nautobot.page_calls[-1]["filters"] == {}


async def test_list_devices_unknown_role_explains_what_exists(ctx, nautobot):
    text = await error_text(ctx, "list_devices", role="router")
    assert "No dcim.device role 'router'" in text and "Available: Network, Server" in text
    assert nautobot.page_calls == []


async def test_list_devices_rejects_out_of_range_paging(ctx):
    with pytest.raises(InvalidInputError):
        await run(ctx, "list_devices", limit=201)


async def test_get_device_by_id_returns_details_with_interfaces(ctx, nautobot):
    data = await run(ctx, "get_device", device=UUID_DEV1.upper())
    assert nautobot.graphql_calls[-1][1] == {"id": UUID_DEV1}
    assert data["name"] == "device-1" and data["location"] == "Germany → Berlin"
    assert data["interfaces"] == [
        {"name": "eth0", "type": "VIRTUAL", "enabled": True, "mac_address": None,
         "description": "", "status": "Active", "ip_addresses": ["10.0.0.2/24"]},
    ]
    assert data["interfaces_truncated"] is False


async def test_get_device_by_name_looks_the_id_up_first(ctx, nautobot):
    nautobot.list_rows["devices"] = [DEVICE_ROW]
    await run(ctx, "get_device", device="device-1")
    assert nautobot.page_calls[0]["filters"] == {"name": ["device-1"]}
    assert nautobot.graphql_calls[-1][1] == {"id": UUID_DEV1}


async def test_get_device_unknown_name_points_to_list_devices(ctx, nautobot):
    nautobot.list_rows["devices"] = []
    text = await error_text(ctx, "get_device", device="nope")
    assert "No device 'nope'" in text and "list_devices" in text


def _answer_by_filter(nautobot, rows_by_filter):
    """Make the fake answer each device lookup by the filter used, as Nautobot would."""
    plain = nautobot.list_page

    async def list_page(root, selection, filters, *, limit, offset):
        await plain(root, selection, filters, limit=limit, offset=offset)
        (name,) = filters
        nautobot.list_rows["devices"] = rows_by_filter.get(name, [])
        return await plain(root, selection, filters, limit=limit, offset=offset)

    nautobot.list_page = list_page


async def test_get_device_falls_back_to_a_case_insensitive_name(ctx, nautobot):
    _answer_by_filter(nautobot, {"name__ie": [DEVICE_ROW]})
    data = await run(ctx, "get_device", device="DEVICE-1")
    assert data["name"] == DEVICE_ROW["name"]
    tried = [c["filters"] for c in nautobot.page_calls if "name" in str(c["filters"])]
    assert {"name": ["DEVICE-1"]} in tried and {"name__ie": ["DEVICE-1"]} in tried


async def test_get_device_finds_a_full_name_from_its_short_hostname(ctx, nautobot):
    full = {**DEVICE_ROW, "name": "device-1.local.zz"}
    _answer_by_filter(nautobot, {"name__isw": [full]})
    await run(ctx, "get_device", device="device-1")
    filters = [c["filters"] for c in nautobot.page_calls]
    assert {"name__isw": ["device-1."]} in filters
    assert nautobot.graphql_calls[-1][1] == {"id": UUID_DEV1}


async def test_a_short_hostname_in_two_domains_is_ambiguous_not_guessed(ctx, nautobot):
    first = {**DEVICE_ROW, "name": "device-1.a.zz"}
    second = {**DEVICE_ROW, "id": UUID_DEV2, "name": "device-1.b.zz"}
    _answer_by_filter(nautobot, {"name__isw": [first, second]})
    text = await error_text(ctx, "get_device", device="device-1")
    assert "matches 2 devices" in text
    assert "device-1.a.zz" in text and "device-1.b.zz" in text


async def test_an_exact_name_is_not_looked_up_any_further(ctx, nautobot):
    nautobot.list_rows["devices"] = [DEVICE_ROW]
    await run(ctx, "get_device", device="device-1")
    assert len(nautobot.page_calls) == 2  # the exact lookup, then the interfaces


async def test_the_not_found_message_says_what_was_tried(ctx, nautobot):
    nautobot.list_rows["devices"] = []
    text = await error_text(ctx, "get_device", device="nope")
    assert "ignoring case" in text and "nope.example.com" in text


async def test_get_device_duplicate_names_are_ambiguous(ctx, nautobot):
    other = {**DEVICE_ROW, "id": UUID_DEV2, "location": {"id": UUID_BER, "name": "Texas Site"}}
    nautobot.list_rows["devices"] = [DEVICE_ROW, other]
    text = await error_text(ctx, "get_device", device="device-1")
    assert "'device-1' matches 2 devices" in text
    assert UUID_DEV1 in text and UUID_DEV2 in text and "Retry with the id" in text


async def test_get_device_truncates_very_long_interface_lists(ctx, nautobot):
    nautobot.list_rows["interfaces"] = [
        {"name": f"e{i}", "type": "1000base-t", "enabled": True, "mac_address": None,
         "description": "", "status": {"name": "Active"}, "ip_addresses": []}
        for i in range(100)
    ]
    nautobot.has_more = True
    data = await run(ctx, "get_device", device=UUID_DEV1)
    assert len(data["interfaces"]) == 100 and data["interfaces_truncated"] is True
    call = nautobot.page_calls[-1]
    assert call["root"] == "interfaces" and call["limit"] == 100
    assert call["filters"] == {"device_id": [UUID_DEV1]}


async def test_get_device_unknown_id_is_an_error(ctx, nautobot):
    nautobot.device_detail = None
    text = await error_text(ctx, "get_device", device=UUID_DEV1)
    assert f"No device with id '{UUID_DEV1}'" in text


async def test_ambiguous_name_says_when_the_match_list_is_capped(ctx, nautobot):
    nautobot.list_rows["devices"] = [DEVICE_ROW, {**DEVICE_ROW, "id": UUID_DEV2}]
    nautobot.has_more = True
    text = await error_text(ctx, "get_device", device="device-1")
    assert "at least 2 devices" in text and "list truncated" in text


async def test_list_device_types_and_platforms_show_manufacturer(ctx):
    types = await run(ctx, "list_device_types")
    assert types["items"][0] == {"model": "networkA", "manufacturer": "NetworkInc"}
    platforms = await run(ctx, "list_platforms")
    assert platforms["items"][0] == {
        "name": "Cisco IOS", "manufacturer": None, "network_driver": "cisco_ios",
    }


# -- list_interfaces: a device with more interfaces than get_device shows -------------------------


async def test_list_interfaces_resolves_the_device_then_pages_its_interfaces(ctx, nautobot):
    nautobot.list_rows["devices"] = [DEVICE_ROW]
    data = await run(ctx, "list_interfaces", device="device-1", limit=50, offset=100)
    device_lookup, interfaces = nautobot.page_calls
    assert device_lookup["filters"] == {"name": ["device-1"]}
    assert interfaces["root"] == "interfaces"
    assert interfaces["filters"] == {"device_id": [UUID_DEV1]}
    assert (interfaces["limit"], interfaces["offset"]) == (50, 100)
    assert data["offset"] == 100 and data["returned"] == 1
    assert data["items"][0] == {
        "name": "eth0", "type": "VIRTUAL", "enabled": True, "mac_address": None,
        "description": "", "status": "Active", "ip_addresses": ["10.0.0.2/24"],
    }


async def test_list_interfaces_by_device_id_skips_the_name_lookup(ctx, nautobot):
    data = await run(ctx, "list_interfaces", device=UUID_DEV1)
    assert [c["root"] for c in nautobot.page_calls] == ["interfaces"]
    assert data["applied_filters"]["device"] == "device-1"  # the name, looked up from the id


async def test_list_interfaces_reports_the_device_it_resolved_not_the_text_asked(ctx, nautobot):
    old = {**DEVICE_ROW, "name": "lab.old"}
    _answer_by_filter(nautobot, {"name__isw": [old]})
    data = await run(ctx, "list_interfaces", device="lab")
    assert data["applied_filters"]["device"] == "lab.old"


async def test_list_interfaces_filters_by_part_of_the_name(ctx, nautobot):
    data = await run(ctx, "list_interfaces", device=UUID_DEV1, name_contains="Gig")
    assert nautobot.page_calls[0]["filters"] == {"device_id": [UUID_DEV1], "name__ic": ["Gig"]}
    assert data["applied_filters"] == {"device": "device-1", "name_contains": "Gig"}


async def test_list_interfaces_says_when_more_remain(ctx, nautobot):
    nautobot.has_more = True
    data = await run(ctx, "list_interfaces", device=UUID_DEV1, limit=1)
    assert data["has_more"] is True


async def test_list_interfaces_unknown_device_and_bad_paging_are_clear_errors(ctx, nautobot):
    nautobot.list_rows["devices"] = []
    assert "No device 'nope'" in await error_text(ctx, "list_interfaces", device="nope")
    assert "limit must be between" in await error_text(
        ctx, "list_interfaces", device=UUID_DEV1, limit=0
    )
    assert "offset must be between" in await error_text(
        ctx, "list_interfaces", device=UUID_DEV1, offset=-1
    )


# -- cabling: optional, so an uncabled interface stays as short as before ------------------------

CABLED = {
    **INTERFACE_ROWS[0],
    "name": "eth1",
    "cable": {"id": "cable-1", "label": "uplink", "status": {"name": "Connected"}},
    "connected_endpoint": {
        "__typename": "InterfaceType", "name": "Ethernet0/1",
        "device": {"id": "dev-sw1", "name": "switch-1"},
    },
}


async def test_a_cabled_interface_shows_its_cable_and_the_interface_at_the_other_end(ctx, nautobot):
    nautobot.list_rows["interfaces"] = [CABLED]
    item = (await run(ctx, "list_interfaces", device=UUID_DEV1))["items"][0]
    assert item["cable"] == {"id": "cable-1", "status": "Connected", "label": "uplink"}
    assert item["connected_to"] == {
        "device": "switch-1", "device_id": "dev-sw1", "interface": "Ethernet0/1",
    }


async def test_an_interface_without_a_cable_has_no_cable_keys(ctx, nautobot):
    row = {**INTERFACE_ROWS[0], "cable": None, "connected_endpoint": None}
    nautobot.list_rows["interfaces"] = [row]
    item = (await run(ctx, "list_interfaces", device=UUID_DEV1))["items"][0]
    assert "cable" not in item and "connected_to" not in item


async def test_an_empty_cable_label_is_left_out(ctx, nautobot):
    row = {**CABLED, "cable": {"id": "cable-1", "label": "", "status": None}}
    nautobot.list_rows["interfaces"] = [row]
    item = (await run(ctx, "list_interfaces", device=UUID_DEV1))["items"][0]
    assert item["cable"] == {"id": "cable-1", "status": None}


@pytest.mark.parametrize(
    "endpoint",
    [
        {"__typename": "CircuitTerminationType"},
        {"__typename": "InterfaceType"},
        {"__typename": "InterfaceType", "name": "e1", "device": None},
    ],
)
async def test_only_an_interface_with_a_name_counts_as_the_other_end(ctx, nautobot, endpoint):
    nautobot.list_rows["interfaces"] = [{**CABLED, "connected_endpoint": endpoint}]
    item = (await run(ctx, "list_interfaces", device=UUID_DEV1))["items"][0]
    if endpoint.get("name"):
        assert item["connected_to"] == {"device": None, "device_id": None, "interface": "e1"}
    else:
        assert "connected_to" not in item


async def test_the_cabling_is_selected_without_the_3_2_only_cable_interfaces(ctx, nautobot):
    from nautobot_read.queries.dcim import INTERFACE_SELECTION

    assert "cable {" in INTERFACE_SELECTION and "connected_endpoint" in INTERFACE_SELECTION
    cable = INTERFACE_SELECTION.split("cable {", 1)[1].split("}", 1)[0]
    assert "interfaces" not in cable  # CableType.interfaces exists only from Nautobot 3.2


async def test_list_interfaces_cabled_only_filters_on_has_cable(ctx, nautobot):
    data = await run(ctx, "list_interfaces", device=UUID_DEV1, cabled_only=True)
    assert nautobot.page_calls[0]["filters"] == {"device_id": [UUID_DEV1], "has_cable": True}
    assert data["applied_filters"] == {"device": "device-1", "cabled_only": True}


async def test_list_interfaces_without_cabled_only_sends_no_cable_filter(ctx, nautobot):
    await run(ctx, "list_interfaces", device=UUID_DEV1)
    assert "has_cable" not in nautobot.page_calls[0]["filters"]


# -- list_interfaces_by_mac: which interface has this documented MAC -----------------------------

MAC_ROW = {
    "name": "Ethernet0/0", "type": "1000base-t", "enabled": True,
    "mac_address": "AA:BB:CC:00:01:00", "status": {"name": "Active"},
    "ip_addresses": [{"address": "192.168.178.240/24"}],
    "device": {"id": UUID_DEV1, "name": "device-1"},
}


async def test_list_interfaces_by_mac_returns_the_interface_with_its_device(ctx, nautobot):
    nautobot.list_rows["interfaces"] = [MAC_ROW]
    data = await run(ctx, "list_interfaces_by_mac", mac_address="AA:BB:CC:00:01:00")
    call = nautobot.page_calls[-1]
    assert call["root"] == "interfaces"
    assert call["filters"] == {"mac_address": ["AA:BB:CC:00:01:00"]}
    assert data["items"] == [
        {
            "device": "device-1", "device_id": UUID_DEV1, "interface": "Ethernet0/0",
            "mac_address": "AA:BB:CC:00:01:00", "type": "1000base-t", "enabled": True,
            "status": "Active", "ip_addresses": ["192.168.178.240/24"],
        }
    ]
    assert data["applied_filters"] == {"mac_address": "AA:BB:CC:00:01:00"}
    assert data["total"] == 1


@pytest.mark.parametrize(
    "written",
    ["aabb.cc00.0100", "AA:BB:CC:00:01:00", "aa:bb:cc:00:01:00", "aa-bb-cc-00-01-00",
     "aabbcc000100", " AABB.CC00.0100 "],
)
async def test_list_interfaces_by_mac_sends_every_notation_in_one_canonical_form(
    ctx, nautobot, written
):
    await run(ctx, "list_interfaces_by_mac", mac_address=written)
    assert nautobot.page_calls[-1]["filters"] == {"mac_address": ["AA:BB:CC:00:01:00"]}


async def test_list_interfaces_by_mac_with_no_match_is_an_empty_page_not_an_error(ctx, nautobot):
    nautobot.list_rows["interfaces"] = []
    data = await run(ctx, "list_interfaces_by_mac", mac_address="aabb.cc00.0999")
    assert data["items"] == [] and data["returned"] == 0 and data["total"] == 0


async def test_list_interfaces_by_mac_can_match_several_interfaces(ctx, nautobot):
    other = {**MAC_ROW, "name": "Port-channel10", "device": {"id": UUID_DEV2, "name": "device-2"}}
    nautobot.list_rows["interfaces"] = [MAC_ROW, other]
    data = await run(ctx, "list_interfaces_by_mac", mac_address="aabb.cc00.0100")
    assert [(i["device"], i["interface"]) for i in data["items"]] == [
        ("device-1", "Ethernet0/0"), ("device-2", "Port-channel10"),
    ]


async def test_list_interfaces_by_mac_pages_and_reports_more(ctx, nautobot):
    nautobot.has_more = True
    data = await run(
        ctx, "list_interfaces_by_mac", mac_address="aabb.cc00.0100", limit=1, offset=3
    )
    call = nautobot.page_calls[-1]
    assert (call["limit"], call["offset"]) == (1, 3)
    assert data["has_more"] is True


async def test_list_interfaces_by_mac_tolerates_an_interface_without_a_device_or_ips(ctx, nautobot):
    nautobot.list_rows["interfaces"] = [
        {"name": "lo0", "type": "virtual", "enabled": None, "mac_address": "00:00:00:00:00:00",
         "status": None, "ip_addresses": None, "device": None}
    ]
    [item] = (await run(ctx, "list_interfaces_by_mac", mac_address="00:00:00:00:00:00"))["items"]
    assert item["device"] is None and item["device_id"] is None
    assert item["ip_addresses"] == [] and item["status"] is None


@pytest.mark.parametrize(
    "bad", ["", "  ", "aabb.cc00", "zzzz.zzzz.zzzz", "aabb.cc00.0100.0000", "10.0.0.1"]
)
async def test_list_interfaces_by_mac_rejects_a_malformed_mac_before_calling_nautobot(
    ctx, nautobot, bad
):
    with pytest.raises(InvalidInputError, match="MAC"):
        await run(ctx, "list_interfaces_by_mac", mac_address=bad)
    assert nautobot.page_calls == []


async def test_list_devices_by_contact_and_team_uses_nautobots_spelling(ctx, nautobot):
    nautobot.list_rows["devices"] = [DEVICE_ROW]
    data = await run(ctx, "list_devices", contact="jane doe", team="NOC")
    assert nautobot.page_calls[-1]["filters"] == {"contacts": ["Jane Doe"], "teams": ["noc"]}
    assert data["applied_filters"] == {"contact": "Jane Doe", "team": "noc"}


async def test_list_devices_unknown_team_explains_what_exists(ctx, nautobot):
    text = await error_text(ctx, "list_devices", team="contact-1")
    assert "No team 'contact-1'" in text and "Available: noc" in text
    assert nautobot.page_calls == []


async def test_list_devices_looks_a_team_up_by_name_when_there_are_too_many(ctx, nautobot):
    nautobot.too_large = ("teams",)
    nautobot.list_rows["teams"] = [{"name": "noc"}]
    data = await run(ctx, "list_devices", team=" NOC ")
    assert nautobot.page_calls[0]["filters"] == {"name__ie": ["NOC"]}
    assert nautobot.page_calls[-1]["filters"] == {"teams": ["noc"]}
    assert data["applied_filters"] == {"team": "noc"}


async def test_list_devices_looks_a_tenant_up_by_name_when_there_are_too_many(ctx, nautobot):
    nautobot.too_large = ("tenants",)
    nautobot.list_rows["tenants"] = [{"name": "Tenant-1"}]
    data = await run(ctx, "list_devices", tenant=" tenant-1 ")
    assert nautobot.page_calls[0]["filters"] == {"name__ie": ["tenant-1"]}
    assert nautobot.page_calls[-1]["filters"] == {"tenant": ["Tenant-1"]}
    assert data["applied_filters"] == {"tenant": "Tenant-1"}


async def test_list_devices_unknown_contact_when_there_are_too_many(ctx, nautobot):
    nautobot.too_large = ("contacts",)
    text = await error_text(ctx, "list_devices", contact="nobody")
    assert "No contact 'nobody'" in text
    assert [call["root"] for call in nautobot.page_calls] == ["contacts"]

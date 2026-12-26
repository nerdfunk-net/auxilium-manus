"""``list_device_identities``: every device, with the path of its location."""

from nautobot_read.queries.dcim import list_device_identities
from tests.conftest import DEVICE_ROW


async def test_every_device_comes_with_its_location_path(ctx, nautobot):
    nautobot.list_rows["devices"] = [DEVICE_ROW]

    rows = await list_device_identities(ctx, max_items=10)

    assert [(row["name"], row["location_path"]) for row in rows] == [
        ("device-1", "Germany → Berlin")
    ]
    assert rows[0]["platform"] == {"name": "Cisco IOS"}
    selection = nautobot.all_calls[-1]["selection"]
    assert "serial" in selection and "primary_ip4 { address }" in selection


async def test_names_narrow_the_listing_in_nautobot(ctx, nautobot):
    nautobot.list_rows["devices"] = [DEVICE_ROW]

    await list_device_identities(ctx, max_items=10, names=["device-1"])

    assert nautobot.all_calls[-1]["filters"] == {"name": ["device-1"]}


async def test_custom_field_values_are_read_only_when_asked(ctx, nautobot):
    nautobot.list_rows["devices"] = [DEVICE_ROW]

    await list_device_identities(ctx, max_items=10)
    await list_device_identities(ctx, max_items=10, custom_fields=True)

    without, with_them = (call["selection"] for call in nautobot.all_calls[-2:])
    assert "_custom_field_data" not in without
    assert "_custom_field_data" in with_them


async def test_further_attributes_are_read_only_when_asked(ctx, nautobot):
    nautobot.list_rows["devices"] = [DEVICE_ROW]

    await list_device_identities(ctx, max_items=10)
    await list_device_identities(ctx, max_items=10, details=True)

    without, with_them = (call["selection"] for call in nautobot.all_calls[-2:])
    for part in ("rack { name }", "position", "manufacturer"):
        assert part not in without
        assert part in with_them


async def test_device_type_custom_values_are_read_only_when_asked(ctx, nautobot):
    nautobot.list_rows["devices"] = [DEVICE_ROW]

    await list_device_identities(ctx, max_items=10)
    await list_device_identities(ctx, max_items=10, device_type_custom_fields=True)

    without, with_them = (call["selection"] for call in nautobot.all_calls[-2:])
    assert "device_type { _custom_field_data }" not in without
    assert "device_type { _custom_field_data }" in with_them

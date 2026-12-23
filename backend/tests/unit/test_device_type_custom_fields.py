"""Custom fields of the device type: queried with "Poll Custom Fields", usable and gated."""

from __future__ import annotations

from models.workflow_context import DeviceContext
from services.ai_assistant.data_sharing import SharingPolicy, filter_nautobot_attributes
from services.nautobot.devices.attribute_bag import (
    attributes_from_detail,
    build_device_attributes_query,
)
from services.workflow_context.attribute_path import resolve_device_attribute
from workflow_steps.common.value_expression import build_resolved_update_data


def _detail() -> dict:
    return {
        "name": "r1",
        "_custom_field_data": {"site": "a"},
        "device_type": {"model": "C9300", "_custom_field_data": {"eol": "2030", "os": ["a", "b"]}},
    }


def _device() -> DeviceContext:
    return DeviceContext(
        id="d1",
        name="r1",
        hostname="r1",
        source="nautobot",
        attribute_bags={"nautobot": attributes_from_detail(_detail())},
    )


def test_the_query_selects_the_device_type_custom_fields_only_on_request() -> None:
    query = build_device_attributes_query()
    block = query[query.index("device_type {") : query.index("platform {")]

    assert "_custom_field_data @include(if: $get_custom_fields)" in block


def test_the_bag_renames_them_without_changing_the_response() -> None:
    detail = _detail()

    bag = attributes_from_detail(detail)

    assert bag["device_type"] == {
        "model": "C9300",
        "custom_fields": {"eol": "2030", "os": ["a", "b"]},
    }
    assert bag["custom_fields"] == {"site": "a"}
    assert detail == _detail()


def test_a_device_type_without_the_field_is_left_as_it_is() -> None:
    assert attributes_from_detail({"device_type": {"model": "x"}})["device_type"] == {"model": "x"}
    assert attributes_from_detail({"device_type": None})["device_type"] is None


def test_a_later_step_can_read_and_write_them() -> None:
    device = _device()

    assert resolve_device_attribute(device, "nautobot.device_type.custom_fields.eol") == "2030"

    data = build_resolved_update_data(
        device=device,
        raw_fields={
            "custom_fields": {
                "os_list": {"enabled": True, "value": "{nautobot.device_type.custom_fields.os}"}
            }
        },
    )
    assert data["custom_fields"] == {"os_list": ["a", "b"]}


def test_the_ai_gets_them_only_with_the_custom_fields_switch() -> None:
    bag = attributes_from_detail(_detail())

    closed, _ = filter_nautobot_attributes(SharingPolicy(inventory=True), bag)
    opened, _ = filter_nautobot_attributes(SharingPolicy(inventory=True, custom_fields=True), bag)

    assert closed["device_type"] == {
        "model": "C9300",
        "custom_fields": {"not_shared": "custom_fields"},
    }
    assert opened["device_type"]["custom_fields"]["eol"] == "2030"

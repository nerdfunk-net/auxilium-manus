"""SharingPolicy categories and the run attribute mask."""

from __future__ import annotations

import json
import logging

import pytest

from services.ai_assistant.data_sharing import (
    ALWAYS,
    NEVER,
    DataClass,
    SharingPolicy,
    filter_nautobot_attributes,
    mask_run_attributes,
    project_fields,
    withheld_marker,
)
from services.ai_assistant.tools.base import _NOT_SHARED


def test_default_policy_shares_nothing() -> None:
    policy = SharingPolicy()

    assert not any(policy.allows(c) for c in DataClass)
    assert policy.describe() == "nothing"


def test_categories_require_the_base_switch() -> None:
    policy = SharingPolicy(addresses=True, custom_fields=True, config_context=True)

    assert not policy.allows(DataClass.ADDRESSES)
    assert not policy.allows(DataClass.CUSTOM_FIELDS)
    assert not policy.allows(DataClass.CONFIG_CONTEXT)


def test_content_is_independent_of_inventory() -> None:
    assert SharingPolicy(content=True).allows(DataClass.CONTENT)
    assert not SharingPolicy(content=True).allows(DataClass.INVENTORY)


def test_describe_lists_what_is_on() -> None:
    policy = SharingPolicy(inventory=True, custom_fields=True, content=True)

    assert policy.describe() == "device basics, custom fields, run and device content"


def test_filter_drops_unknown_names_always_and_does_not_report_them() -> None:
    policy = SharingPolicy(inventory=True, addresses=True, custom_fields=True, config_context=True)

    kept, withheld = filter_nautobot_attributes(policy, {"name": "a", "weird": 1, "serial": "S"})

    assert kept == {"name": "a", "serial": "S"} and withheld == {}


def test_filter_marks_a_withheld_attribute_with_its_class() -> None:
    kept, withheld = filter_nautobot_attributes(
        SharingPolicy(inventory=True), {"name": "a", "serial": "S", "weird": 1}
    )

    assert kept == {"name": "a"}
    assert withheld == {"serial": {"not_shared": "device_addresses"}}


def test_nautobot_bag_goes_through_the_allow_list() -> None:
    bag = {
        "nautobot": {
            "name": "sw",
            "primary_ip4": {"address": "10.0.0.1"},
            "custom_fields": {"a": 1},
            "comments": "the admin password is hunter2",
        },
    }

    masked = mask_run_attributes(SharingPolicy(inventory=True, custom_fields=True), bag)["nautobot"]

    assert masked["name"] == "sw" and masked["custom_fields"] == {"a": 1}
    assert "primary_ip4" not in masked and "comments" not in masked  # nautobot comments never sent
    assert masked["withheld"] == {"primary_ip4": {"not_shared": "device_addresses"}}
    assert bag["nautobot"]["primary_ip4"] == {"address": "10.0.0.1"}  # input untouched


def test_pyats_bag_is_key_names_only_with_base_switch() -> None:
    bags = {"pyats": {"host": "10.0.0.9", "username": "admin", "comments": "x"}}

    masked = mask_run_attributes(SharingPolicy(inventory=True), bags)["pyats"]

    assert masked["keys"] == ["comments", "host", "username"]
    assert "10.0.0.9" not in str(masked) and "admin" not in str(masked["keys"][1:])
    assert masked["not_shared"] == "content_data"


def test_content_switch_releases_other_bags_with_deny_list() -> None:
    bags = {"other": [{"config_context": {"k": "v"}, "keep": 1}]}

    masked = mask_run_attributes(SharingPolicy(inventory=True, content=True), bags)

    assert masked["other"][0] == {"config_context": {"not_shared": "config_context"}, "keep": 1}


def test_report_data_is_independent_of_the_other_classes() -> None:
    assert SharingPolicy(report_data=True).allows(DataClass.REPORT_DATA)
    assert not SharingPolicy(report_data=True).allows(DataClass.INVENTORY)
    assert not SharingPolicy(inventory=True, content=True).allows(DataClass.REPORT_DATA)


def test_describe_names_report_data() -> None:
    assert SharingPolicy(report_data=True).describe() == "report data"
    assert (
        SharingPolicy(inventory=True, report_data=True).describe() == "device basics, report data"
    )


def test_known_secret_bare_on_a_line_becomes_a_token() -> None:
    from services.ai_assistant.redaction import Redactor

    redactor = Redactor()
    redactor.add_known_secrets(["Sup3rS3cretPw", "short"])
    out = redactor.redact("login ok\nSup3rS3cretPw\nshort stays")

    assert "Sup3rS3cretPw" not in out and "__SECRET_" in out
    assert "short stays" in out  # values under 8 characters are never tracked
    assert "Sup3rS3cretPw" in redactor.restore(out)


# -- project_fields (H3) ------------------------------------------------------------------------

RULES = {
    "name": ALWAYS,
    "role": DataClass.INVENTORY,
    "ip": DataClass.ADDRESSES,
    "note": DataClass.CONTENT,
    "comments": NEVER,
}
ITEM = {"name": "sw-1", "role": "access", "ip": "10.0.0.1", "note": "", "comments": "x"}


def test_project_fields_keeps_what_the_switches_allow_and_marks_the_rest() -> None:
    kept, withheld = project_fields(SharingPolicy(inventory=True), ITEM, RULES)

    assert kept == {"name": "sw-1", "role": "access"}
    assert withheld == {
        "ip": {"not_shared": "device_addresses"},
        "note": {"not_shared": "content_data"},
    }


def test_project_fields_with_every_switch_keeps_every_ruled_field_but_never() -> None:
    every = SharingPolicy(inventory=True, addresses=True, content=True)

    kept, withheld = project_fields(every, ITEM, RULES)

    assert kept == {"name": "sw-1", "role": "access", "ip": "10.0.0.1", "note": ""}
    assert withheld == {}


def test_the_withheld_marker_is_what_the_choke_point_reads() -> None:
    for data_class in DataClass:
        text = json.dumps({"withheld_fields": {"f": withheld_marker(data_class)}}, indent=1)
        assert _NOT_SHARED.findall(text) == [data_class.value]


def test_an_unknown_field_is_dropped_and_logged_and_never_is_not(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="services.ai_assistant.data_sharing")

    kept, withheld = project_fields(
        SharingPolicy(inventory=True), {**ITEM, "surprise": 1, "zeta": 2}, RULES
    )

    assert "surprise" not in kept and "surprise" not in withheld and "comments" not in withheld
    assert [r.getMessage() for r in caplog.records] == [
        "Fields without a sharing rule left out: surprise, zeta"
    ]


def test_skip_empty_drops_none_and_does_not_report_empty_withheld_fields() -> None:
    item = {"name": None, "role": "access", "ip": "", "note": None}

    loud = project_fields(SharingPolicy(inventory=True), item, RULES)
    quiet = project_fields(SharingPolicy(inventory=True), item, RULES, skip_empty=True)

    assert loud == (
        {"name": None, "role": "access"},
        {"ip": withheld_marker(DataClass.ADDRESSES), "note": withheld_marker(DataClass.CONTENT)},
    )
    assert quiet == ({"role": "access"}, {})

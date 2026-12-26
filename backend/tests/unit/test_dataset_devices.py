"""The dataset ``devices`` with Nautobot custom fields (GENERIC_QUERY.md §66.16)."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from models.reports import Filter, ReportQuery
from services.datasets.devices import build_device_rows, devices_dataset
from services.datasets.query import DatasetError, FieldRefusedError, resolve, run

TODAY = date(2026, 12, 26)
FIELDS = [
    {
        "key": "end_of_support",
        "label": "End of Support",
        "type": "date",
        "description": "",
        "choices": [],
    },
    {"key": "net", "label": "Net", "type": "select", "description": "Network", "choices": ["lab"]},
    {"key": "ports", "label": "Ports", "type": "integer", "description": "", "choices": []},
    {"key": "zones", "label": "Zones", "type": "multi-select", "description": "", "choices": []},
]
SHARES = frozenset({"inventory", "custom_fields", "addresses"})
HOLDS = frozenset({"sources.nautobot:read"})
DATASET = devices_dataset(FIELDS)


def _raw(name: str, **custom: Any) -> dict[str, Any]:
    return {
        "id": f"id-{name}",
        "name": name,
        "location_path": "CityA",
        "role": {"name": "Network"},
        "status": {"name": "Active"},
        "serial": "SN",
        "primary_ip4": {"address": "10.0.0.1/24"},
        "_custom_field_data": custom,
    }


ROWS = build_device_rows(
    [
        _raw("old", end_of_support="2026-01-31", net="lab", ports=8, zones=["a", "b"]),
        _raw("new", end_of_support="2027-05-01", net="prod"),
        _raw("none"),
    ],
    FIELDS,
)


def _names(*filters: Filter, **over: Any) -> list[str]:
    query = ReportQuery(
        source="datasets", dataset="devices", filters=list(filters), select=["device_name"], **over
    )
    resolved = resolve(DATASET, query, holds=HOLDS, shares=SHARES, today=TODAY)
    return [row[0] for row in run(DATASET, resolved, ROWS).rows]


def test_past_end_of_support_is_judged_against_the_servers_date() -> None:
    assert _names(Filter(field="cf_end_of_support", op="lt", value="today")) == ["old"]


def test_a_date_can_be_compared_with_a_given_day() -> None:
    assert _names(Filter(field="cf_end_of_support", op="gt", value="2026-01-31")) == ["new"]


@pytest.mark.parametrize("value", ["soon", "31.01.2026", 2026, "2026-13-01"])
def test_something_that_is_no_date_is_refused(value: object) -> None:
    with pytest.raises(DatasetError, match="date"):
        _names(Filter(field="cf_end_of_support", op="lt", value=value))


def test_values_keep_their_types() -> None:
    old = ROWS[0]

    assert (old["cf_ports"], old["cf_zones"], old["primary_ip4"]) == (8, "a, b", "10.0.0.1/24")
    assert ROWS[2]["cf_net"] is None
    assert _names(Filter(field="cf_net", op="eq", value="lab")) == ["old"]
    assert _names(Filter(field="cf_ports", op="gte", value=8)) == ["old"]


def test_the_meaning_carries_label_description_and_choices() -> None:
    meaning = DATASET.field("cf_net").meaning

    assert "Net" in meaning and "Network" in meaning and "lab" in meaning


@pytest.mark.parametrize(
    ("field", "switch"), [("cf_net", "custom_fields"), ("serial", "addresses")]
)
def test_a_field_behind_its_own_switch_is_refused(field: str, switch: str) -> None:
    query = ReportQuery(source="datasets", dataset="devices", select=[field])

    with pytest.raises(FieldRefusedError, match=switch):
        resolve(DATASET, query, holds=HOLDS, shares=SHARES - {switch}, today=TODAY)


# -- locations are a tree --------------------------------------------------------------------------

PLACES = build_device_rows(
    [
        _raw("top") | {"location_path": "Germany → CityA"},
        _raw("child") | {"location_path": "Germany → CityA → Room 1"},
        _raw("other") | {"location_path": "Germany → CityAB"},
        _raw("nowhere") | {"location_path": ""},
    ],
    FIELDS,
)


@pytest.mark.parametrize(
    ("op", "value", "expected"),
    [
        ("eq", "CityA", ["child", "top"]),
        ("eq", "citya", ["child", "top"]),
        ("eq", "Germany → CityA", ["child", "top"]),
        ("eq", "Room 1", ["child"]),
        ("in", ["Room 1", "CityAB"], ["child", "other"]),
        ("ne", "CityA", ["nowhere", "other"]),
    ],
)
def test_a_location_includes_its_child_locations(
    op: str, value: object, expected: list[str]
) -> None:
    query = ReportQuery(
        source="datasets",
        dataset="devices",
        filters=[Filter(field="location", op=op, value=value)],
        select=["device_name"],
    )
    resolved = resolve(DATASET, query, holds=HOLDS, shares=SHARES, today=TODAY)

    assert sorted(row[0] for row in run(DATASET, resolved, PLACES).rows) == expected


@pytest.mark.parametrize("value", ["Germany > CityA", "germany>citya", "Germany→CityA"])
def test_a_location_path_may_be_written_either_way(value: str) -> None:
    query = ReportQuery(
        source="datasets",
        dataset="devices",
        filters=[Filter(field="location", op="eq", value=value)],
        select=["device_name"],
    )
    resolved = resolve(DATASET, query, holds=HOLDS, shares=SHARES, today=TODAY)

    assert sorted(row[0] for row in run(DATASET, resolved, PLACES).rows) == ["child", "top"]


@pytest.mark.parametrize("value", ["20260131", "2026-W01-1"])
def test_only_plain_iso_days_are_dates(value: str) -> None:
    with pytest.raises(DatasetError, match="date"):
        _names(Filter(field="cf_end_of_support", op="lt", value=value))


def test_numbers_and_booleans_stored_as_text_are_read() -> None:
    fields = [
        {"key": "n", "type": "integer", "label": "n"},
        {"key": "b", "type": "boolean", "label": "b"},
        {"key": "j", "type": "json", "label": "j"},
    ]
    row = build_device_rows([_raw("r", n="8", b="False", j={"a": 1})], fields)[0]

    assert (row["cf_n"], row["cf_b"], row["cf_j"]) == (8, False, '{"a": 1}')


# -- rack, position and further standard attributes (§66.21) -----------------------------------

DETAILED = build_device_rows(
    [
        _raw("racked")
        | {
            "rack": {"name": "R1"},
            "position": 12,
            "face": "front",
            "asset_tag": "A-1",
            "primary_ip6": {"address": "2001:db8::1/64"},
            "comments": "spare PSU",
            "tags": [{"name": "edge"}, {"name": "core"}],
            "device_type": {"model": "networkA", "manufacturer": {"name": "Cisco"}},
        },
        _raw("loose") | {"face": "", "comments": "", "tags": []},
    ],
    [],
)
EVERYTHING = frozenset({"inventory", "addresses", "content"})


def test_the_standard_attributes_are_read_and_empty_ones_are_none() -> None:
    names = (
        "rack",
        "position",
        "face",
        "manufacturer",
        "tags",
        "asset_tag",
        "primary_ip6",
    )

    assert [DETAILED[0][n] for n in names] == [
        "R1",
        12,
        "front",
        "Cisco",
        "core, edge",
        "A-1",
        "2001:db8::1/64",
    ]
    assert [DETAILED[1][n] for n in names] == [None] * len(names)


def test_devices_can_be_found_by_rack() -> None:
    query = ReportQuery(
        source="datasets",
        dataset="devices",
        filters=[Filter(field="rack", op="eq", value="R1")],
        select=["device_name", "position"],
    )
    resolved = resolve(devices_dataset([]), query, holds=HOLDS, shares=EVERYTHING, today=TODAY)

    assert run(devices_dataset([]), resolved, DETAILED).rows == [["racked", 12]]


@pytest.mark.parametrize(
    ("field", "switch"),
    [
        ("rack", "inventory"),
        ("asset_tag", "addresses"),
        ("primary_ip6", "addresses"),
    ],
)
def test_a_standard_attribute_needs_its_switch(field: str, switch: str) -> None:
    query = ReportQuery(source="datasets", dataset="devices", select=[field])

    with pytest.raises(FieldRefusedError, match=switch):
        resolve(devices_dataset([]), query, holds=HOLDS, shares=EVERYTHING - {switch}, today=TODAY)


# -- custom fields of the device type and the location (§66.22) --------------------------------

EOS_FIELD = {"key": "eos", "label": "End of Support", "type": "date", "choices": []}
INHERITED = devices_dataset([EOS_FIELD], device_type=[EOS_FIELD], location=[EOS_FIELD])
LOCATIONS = {
    "city": {"name": "CityA", "parent": None, "_custom_field_data": {"eos": "2030-01-01"}},
    "room": {"name": "Room 1", "parent": {"id": "city"}, "_custom_field_data": {"eos": None}},
    "lab": {"name": "Lab", "parent": {"id": "city"}, "_custom_field_data": {"eos": "2031-01-01"}},
    "bare": {"name": "Bare", "parent": None, "_custom_field_data": {}},
}


def _placed(name: str, location: str, **custom: Any) -> dict[str, Any]:
    return _raw(name, **custom) | {
        "location": {"id": location},
        "device_type": {"model": "m", "_custom_field_data": {"eos": "2027-01-01"}},
    }


def _inherited_rows() -> list[dict[str, Any]]:
    return build_device_rows(
        [_placed("a", "room", eos="2026-01-01"), _placed("b", "lab"), _placed("c", "bare")],
        [EOS_FIELD],
        device_type=[EOS_FIELD],
        location=[EOS_FIELD],
        locations=LOCATIONS,
    )


def test_every_object_has_its_own_column_and_nothing_is_merged() -> None:
    a, b, _ = _inherited_rows()

    assert (a["cf_eos"], a["device_type_cf_eos"]) == ("2026-01-01", "2027-01-01")
    assert (b["cf_eos"], b["device_type_cf_eos"]) == (None, "2027-01-01")


def test_a_location_value_comes_from_the_nearest_location_that_has_one() -> None:
    found = [(r["location_cf_eos"], r["location_cf_eos__from"]) for r in _inherited_rows()]

    assert found == [("2030-01-01", "CityA"), ("2031-01-01", "CityA → Lab"), (None, None)]


def test_a_location_loop_ends() -> None:
    loop = {"x": {"name": "X", "parent": {"id": "x"}, "_custom_field_data": {}}}

    rows = build_device_rows([_placed("a", "x")], [], location=[EOS_FIELD], locations=loop)

    assert rows[0]["location_cf_eos"] is None


def test_a_field_says_where_else_its_key_exists() -> None:
    meaning = INHERITED.field("device_type_cf_eos").meaning

    assert "device type" in meaning
    assert "cf_eos" in meaning and "location_cf_eos" in meaning


@pytest.mark.parametrize(
    "field", ["device_type_cf_eos", "location_cf_eos", "location_cf_eos__from"]
)
def test_the_new_fields_need_the_custom_field_switch(field: str) -> None:
    query = ReportQuery(source="datasets", dataset="devices", select=[field])

    with pytest.raises(FieldRefusedError, match="custom_fields"):
        resolve(INHERITED, query, holds=HOLDS, shares=SHARES - {"custom_fields"}, today=TODAY)


# -- review of 2026-12-26 ----------------------------------------------------------------------


def test_device_comments_are_never_part_of_the_dataset() -> None:
    assert devices_dataset([]).field("comments") is None
    assert "comments" not in DETAILED[0]


ZONES = {"key": "zones", "label": "Zones", "type": "multi-select", "choices": []}
TAGGED = build_device_rows(
    [
        _raw("one", zones=["lab"]) | {"tags": [{"name": "core"}, {"name": "Lab"}]},
        _raw("two", zones=["laboratory"]) | {"tags": [{"name": "laboratory"}]},
        _raw("none"),
    ],
    [ZONES],
)


def _tagged(field: str, op: str, value: object) -> list[str]:
    dataset = devices_dataset([ZONES])
    query = ReportQuery(
        source="datasets",
        dataset="devices",
        filters=[Filter(field=field, op=op, value=value)],
        select=["device_name"],
    )
    resolved = resolve(dataset, query, holds=HOLDS, shares=SHARES, today=TODAY)
    return sorted(row[0] for row in run(dataset, resolved, TAGGED).rows)


@pytest.mark.parametrize("field", ["tags", "cf_zones"])
@pytest.mark.parametrize(
    ("op", "value", "expected"),
    [
        ("eq", "lab", ["one"]),
        ("in", ["LAB", "laboratory"], ["one", "two"]),
        ("ne", "lab", ["none", "two"]),
        ("eq", "or", []),
    ],
)
def test_a_list_field_matches_whole_entries(
    field: str, op: str, value: object, expected: list[str]
) -> None:
    assert _tagged(field, op, value) == expected


@pytest.mark.parametrize("field", ["tags", "cf_zones"])
def test_a_list_field_refuses_a_substring_search(field: str) -> None:
    with pytest.raises(DatasetError, match="eq"):
        _tagged(field, "contains", "lab")


@pytest.mark.parametrize(
    ("stored", "expected"), [("--5", None), ("²", None), (12.0, 12), (1.5, None)]
)
def test_a_number_that_cannot_be_read_is_empty(stored: object, expected: int | None) -> None:
    field = {"key": "n", "type": "integer", "label": "n"}

    assert build_device_rows([_raw("r", n=stored)], [field])[0]["cf_n"] == expected

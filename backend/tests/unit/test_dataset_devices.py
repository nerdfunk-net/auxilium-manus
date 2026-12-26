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

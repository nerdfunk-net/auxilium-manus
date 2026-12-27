"""The dataset ``device_data``: what Store in DB saved (GENERIC_QUERY.md §66.26)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.dataset_loading import common as dataset_common
from services.ai_assistant.dataset_loading.device_data import (
    DeviceDataRequest,
    load_device_data,
)
from services.ai_assistant.redaction import Redactor
from services.datasets.device_data import KeySeen, RecordSeen, is_secret_storage_key
from tests.unit.test_ai_dataset_tools import ALL, Harness, _row

NOW = datetime.now(UTC)
EVERYTHING = SharingPolicy(inventory=True, content=True, addresses=True)
NO_ADDRESSES = SharingPolicy(inventory=True, content=True)


def _record(
    value: Any,
    *,
    days: int = 0,
    free: bool | None = True,
    description: str = "CheckMK sync state",
) -> RecordSeen:
    return RecordSeen(value, NOW - timedelta(days=days, hours=1), description, free)


class DataHarness(Harness):
    def __init__(
        self,
        root: Path,
        monkeypatch: pytest.MonkeyPatch,
        records: dict[str, RecordSeen],
        **over: Any,
    ) -> None:
        over.setdefault("sharing", EVERYTHING)
        super().__init__(root, monkeypatch, [_row("r1"), _row("r2")], **over)
        self.record_reads: list[str] = []
        self.key_reads = 0

        def load(key: str, names: list[str]) -> dict[str, RecordSeen]:
            self.record_reads.append(key)
            return {name: r for name, r in records.items() if name in names}

        def keys() -> list[KeySeen]:
            self.key_reads += 1
            return [
                KeySeen("checkmk", 2, NOW, ("CheckMK sync state",)),
                KeySeen("password", 1, NOW, ("the password",)),
            ]

        self.reader._load_records = load
        self.reader._load_keys = keys

    def query(self, key: str = "checkmk", **arguments: Any) -> Any:
        filters = [{"field": "storage_name", "op": "eq", "value": key}]
        arguments["filters"] = filters + arguments.get("filters", [])
        return self.call("query_dataset", dataset="device_data", **arguments)

    def rows(self, **arguments: Any) -> list[dict[str, Any]]:
        out = self.query(**arguments)
        assert not out.is_error, out.content
        return json.loads(out.content)["rows"]


def test_value_presence_and_age(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = DataHarness(tmp_path, monkeypatch, {"r1": _record("in_sync", days=8)})

    rows = harness.rows(
        select=["device_name", "stored", "value", "value_type", "age_days", "description"]
    )

    assert rows[0] == {
        "device_name": "r1",
        "stored": True,
        "value": "in_sync",
        "value_type": "text",
        "age_days": 8,
        "description": "CheckMK sync state",
    }
    assert rows[1]["device_name"] == "r2" and rows[1]["stored"] is False
    assert rows[1]["value"] is None


def test_numbers_can_be_compared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = DataHarness(tmp_path, monkeypatch, {"r1": _record(5), "r2": _record("12")})

    rows = harness.rows(
        select=["device_name"], filters=[{"field": "number", "op": "gt", "value": 10}]
    )

    assert rows == [{"device_name": "r2"}]


@pytest.mark.parametrize(
    ("record", "value_type"),
    [
        (_record("top-secret-value", free=False), "secret"),
        (_record("top-secret-value", free=None), "unverified"),
        (_record("foo\nbar\n"), "long_text"),
        (_record("password hunter2"), "withheld"),
        (_record("hostname r1\nenable secret x"), "long_text"),
        (_record("x" * 201), "long_text"),
        (_record({"a": "b"}), "object"),
        (_record(["a"]), "list"),
    ],
)
def test_what_is_not_a_simple_shareable_value_is_never_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, record: RecordSeen, value_type: str
) -> None:
    harness = DataHarness(tmp_path, monkeypatch, {"r1": record})

    out = harness.query(select=["device_name", "value", "value_type", "stored"])
    probe = harness.rows(
        select=["device_name"], filters=[{"field": "value", "op": "not_null", "value": None}]
    )

    assert json.loads(out.content)["rows"][0] == {
        "device_name": "r1",
        "value": None,
        "value_type": value_type,
        "stored": True,
    }
    assert probe == []


def test_an_address_needs_the_address_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    records = {"r1": _record("192.168.178.7")}

    hidden = DataHarness(tmp_path, monkeypatch, records, sharing=NO_ADDRESSES)
    shown = DataHarness(tmp_path, monkeypatch, records)

    assert hidden.rows(select=["value", "value_type"])[0] == {
        "value": None,
        "value_type": "withheld",
    }
    assert shown.rows(select=["value"])[0] == {"value": "192.168.178.7"}


@pytest.mark.parametrize(
    ("holds", "sharing", "needs"),
    [
        (ALL - {"device_data:read"}, EVERYTHING, "device_data:read"),
        (ALL - {"sources.nautobot:read"}, EVERYTHING, "sources.nautobot:read"),
        (ALL, SharingPolicy(inventory=True, content=False), "content"),
        (ALL, SharingPolicy(inventory=False, content=True), "inventory"),
    ],
)
def test_a_missing_right_reads_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    holds: frozenset[str],
    sharing: SharingPolicy,
    needs: str,
) -> None:
    harness = DataHarness(tmp_path, monkeypatch, {}, holds=holds, sharing=sharing)

    query = harness.query()
    describe = harness.call("describe_query_dataset", dataset="device_data")

    for out in (query, describe):
        assert out.is_error and needs in out.content
    assert (harness.record_reads, harness.key_reads, harness.name_filters) == ([], 0, [])
    assert harness.rate_checks == 0


@pytest.mark.parametrize(
    "filters",
    [
        [],
        [{"field": "storage_name", "op": "contains", "value": "check"}],
        [{"field": "storage_name", "op": "eq", "value": "password"}],
        [{"field": "storage_name", "op": "in", "value": ["checkmk", "tacacs_key"]}],
    ],
)
def test_a_query_must_name_a_key_that_may_be_shared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, filters: list[dict[str, Any]]
) -> None:
    harness = DataHarness(tmp_path, monkeypatch, {})

    out = harness.call("query_dataset", dataset="device_data", filters=filters)

    assert out.is_error and "storage_name" in out.content
    assert (harness.record_reads, harness.name_filters, harness.rate_checks) == ([], [], 0)


def test_the_name_survives_the_output_redaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = DataHarness(tmp_path, monkeypatch, {"r1": _record("in_sync")})

    assert harness.rows(select=["storage_name"])[0] == {"storage_name": "checkmk"}


def test_describe_lists_the_keys_but_no_secret_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = DataHarness(tmp_path, monkeypatch, {})

    out = harness.call("describe_query_dataset", dataset="device_data")

    keys = json.loads(out.content)["storage_names"]
    assert [k["storage_name"] for k in keys] == ["checkmk"]
    assert keys[0]["descriptions"] == ["CheckMK sync state"] and keys[0]["records"] == 2
    assert "the password" not in out.content


def test_a_trailing_newline_is_not_part_of_the_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = DataHarness(tmp_path, monkeypatch, {"r1": _record("in_sync\n")})

    assert harness.rows(select=["value"])[0] == {"value": "in_sync"}


@pytest.mark.parametrize(
    ("description", "needle"),
    [("mgmt 192.168.178.7", "192.168.178.7"), ("password hunter2", "hunter2")],
)
def test_a_withheld_description_is_neither_shown_nor_filtered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, description: str, needle: str
) -> None:
    records = {"r1": _record("in_sync", description=description)}
    harness = DataHarness(tmp_path, monkeypatch, records, sharing=NO_ADDRESSES)

    shown = harness.rows(select=["description"])
    probe = harness.rows(
        select=["device_name"],
        filters=[{"field": "description", "op": "contains", "value": needle}],
    )

    assert shown[0] == {"description": None} and probe == []


def test_a_known_credential_is_withheld_before_the_filter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    records = {"r1": _record("Zebra-Window-99", description="uses Zebra-Window-99")}
    harness = DataHarness(tmp_path, monkeypatch, records)
    harness.ctx.redactor.add_known_secrets(["Zebra-Window-99"])

    for field in ("value", "description"):
        condition = {"field": field, "op": "contains", "value": "Zebra-Window-99"}
        assert harness.rows(select=["device_name"], filters=[condition]) == []


def test_a_hidden_storage_name_cannot_be_queried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = DataHarness(tmp_path, monkeypatch, {}, sharing=NO_ADDRESSES)

    out = harness.query("10.9.8.7")

    assert out.is_error and "storage_name" in out.content
    assert (harness.record_reads, harness.name_filters, harness.rate_checks) == ([], [], 0)


def test_a_twin_left_out_by_the_ids_still_makes_the_name_ambiguous(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def identities(_ctx: object, **_: Any) -> list[dict[str, Any]]:
        return [_row("sw01"), _row("sw01", "CityB") | {"id": "id-twin"}]

    monkeypatch.setattr(dataset_common, "list_device_identities", identities)

    async def context() -> object:
        return object()

    loaded = asyncio.run(
        load_device_data(
            context,
            lambda _key, names: {name: _record("from-the-name") for name in names},
            DeviceDataRequest(("checkmk",), True, Redactor()),
            {"sw01"},
            {"id-sw01"},
        )
    )

    assert [(r["stored"], r["value"]) for r in loaded.rows] == [(None, None)]


def test_an_address_in_a_description_is_recorded_on_the_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def identities(_ctx: object, **_: Any) -> list[dict[str, Any]]:
        return [_row("r1")]

    monkeypatch.setattr(dataset_common, "list_device_identities", identities)

    async def context() -> object:
        return object()

    loaded = asyncio.run(
        load_device_data(
            context,
            lambda _key, _names: {"r1": _record("ok", description="mgmt 192.168.178.7")},
            DeviceDataRequest(("checkmk",), True, Redactor()),
            None,
            None,
        )
    )

    assert loaded.data_classes == {"addresses"}


@pytest.mark.parametrize(
    ("name", "secret"),
    [
        ("password", True),
        ("tacacs_key", True),
        ("api-key", True),
        ("wlan_psk", True),
        ("admin_pw", True),
        ("backup_key", False),
        ("config_key", False),
        ("compass", False),
    ],
)
def test_which_storage_names_count_as_secret(name: str, secret: bool) -> None:
    assert is_secret_storage_key(name) is secret


def test_describing_devices_names_the_stored_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = DataHarness(tmp_path, monkeypatch, {})

    out = harness.call("describe_query_dataset", dataset="devices")

    stored = json.loads(out.content)["stored_values"]
    assert stored["dataset"] == "device_data"
    assert [k["storage_name"] for k in stored["storage_names"]] == ["checkmk"]


@pytest.mark.parametrize(
    ("holds", "sharing"),
    [
        (ALL - {"device_data:read"}, EVERYTHING),
        (ALL, SharingPolicy(inventory=True, content=False)),
    ],
)
def test_describing_devices_keeps_the_stored_values_from_others(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    holds: frozenset[str],
    sharing: SharingPolicy,
) -> None:
    harness = DataHarness(tmp_path, monkeypatch, {}, holds=holds, sharing=sharing)

    out = harness.call("describe_query_dataset", dataset="devices")

    assert not out.is_error and "stored_values" not in out.content
    assert harness.key_reads == 0

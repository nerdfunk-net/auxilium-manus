"""The datasets ``prefixes`` and ``ip_addresses`` through the tools (GENERIC_QUERY.md §66.24)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from _ai_helpers import InMemoryResultBackend
from nautobot_read.client import TooManyRowsError

from services.ai_assistant import dataset_reader
from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.dataset_loading import ipam as ipam_loader
from services.ai_assistant.dataset_reader import DbDatasetReader
from services.ai_assistant.providers.base import ToolCall
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.results.access import PERMISSION_CHECK_KEY, RESULT_STORE_KEY
from services.ai_assistant.results.store import ResultStore
from services.ai_assistant.tools.base import Toolbox, ToolContext
from services.ai_assistant.tools.dataset_tools import DATASET_READER_KEY, build_dataset_tools

READ = frozenset({"sources.nautobot:read"})
EVERYTHING = SharingPolicy(inventory=True, addresses=True, custom_fields=True, content=True)
SCAN = {"key": "last_scan", "label": "Last scan", "type": "date", "description": "", "choices": []}


def _prefix(prefix: str, scanned: str | None, namespace: str = "Global") -> dict[str, Any]:
    return {
        "id": f"id-{namespace}-{prefix}",
        "prefix": prefix,
        "type": "network",
        "namespace": {"name": namespace},
        "status": {"name": "Active"},
        "description": "uplinks",
        "vlan": {"vid": 10, "name": "mgmt"},
        "locations": [{"name": "CityA"}],
        "tags": [{"name": "lab"}],
        "parent": {"prefix": "192.168.0.0/16"},
        "_custom_field_data": {"last_scan": scanned},
    }


PREFIXES = [
    _prefix("192.168.178.0/24", "2026-12-01"),
    _prefix("10.0.0.0/8", None),
    _prefix("10.0.0.0/8", "2026-01-01", "black"),
]
ADDRESSES = [
    {
        "id": "ip-1",
        "address": "192.168.178.10/24",
        "dns_name": "host.lab",
        "parent": {"prefix": "192.168.178.0/24", "namespace": {"name": "Global"}},
        "status": {"name": "Active"},
        "tags": [],
        "_custom_field_data": {"last_scan": "2026-12-20"},
    }
]


class _Context:
    source_id = "nautobot"


class _Nautobot:
    async def context(self, *, isolated: bool = False) -> _Context:
        return _Context()


class Harness:
    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        sharing: SharingPolicy = EVERYTHING,
        holds: frozenset[str] = READ,
        too_many: bool = False,
    ) -> None:
        self.calls: list[tuple[str, dict[str, list[str]], bool]] = []
        self.content_types: list[str] = []

        def rows(kind: str, found: list[dict[str, Any]]):
            async def read(
                _ctx: object,
                filters: dict[str, list[str]],
                *,
                max_items: int,
                custom_fields: bool = False,
            ) -> list[dict[str, Any]]:
                self.calls.append((kind, dict(filters), custom_fields))
                if too_many:
                    raise TooManyRowsError("too many")
                return found

            return read

        async def definitions(_ctx: object, content_type: str) -> list[dict[str, Any]]:
            self.content_types.append(content_type)
            return [SCAN]

        monkeypatch.setattr(ipam_loader, "list_prefix_rows", rows("prefixes", PREFIXES))
        monkeypatch.setattr(ipam_loader, "list_ip_address_rows", rows("ips", ADDRESSES))
        monkeypatch.setattr(dataset_reader, "list_custom_fields", definitions)
        reader = DbDatasetReader(
            7,
            nautobot=_Nautobot(),
            holds=lambda required: holds & frozenset(required),
            check_rate=lambda: None,
        )

        async def permitted(required: frozenset[str]) -> bool:
            return required <= holds

        self.ctx = ToolContext(
            user_id=7,
            redactor=Redactor(),
            extras={
                DATASET_READER_KEY: reader,
                RESULT_STORE_KEY: ResultStore(InMemoryResultBackend()),
                PERMISSION_CHECK_KEY: permitted,
            },
            sharing=sharing,
        )

    def call(self, name: str, **arguments: Any):
        box = Toolbox(build_dataset_tools(), self.ctx)
        return asyncio.run(box.execute(ToolCall(id="1", name=name, input=arguments)))

    def rows(self, **arguments: Any) -> list[dict[str, Any]]:
        out = self.call("query_dataset", **arguments)
        assert not out.is_error, out.content
        return json.loads(out.content)["rows"]


def _eq(field: str, value: object, op: str = "eq") -> dict[str, object]:
    return {"field": field, "op": op, "value": value}


def test_when_was_a_prefix_last_scanned(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = Harness(monkeypatch)

    rows = harness.rows(
        dataset="prefixes",
        filters=[_eq("prefix", "192.168.178.0/24")],
        select=["prefix", "namespace", "cf_last_scan"],
    )

    assert rows == [
        {"prefix": "192.168.178.0/24", "namespace": "Global", "cf_last_scan": "2026-12-01"}
    ]
    assert harness.calls == [("prefixes", {"prefix": ["192.168.178.0/24"]}, True)]
    assert set(harness.content_types) == {"ipam.prefix"}
    assert "nautobot:nautobot" in harness.ctx.audit_refs


def test_the_namespace_is_part_of_every_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = Harness(monkeypatch).rows(
        dataset="prefixes", filters=[_eq("cf_last_scan", "2026-06-01", "lt")], select=["prefix"]
    )

    assert rows == [{"prefix": "10.0.0.0/8", "namespace": "black"}]


def test_never_scanned_and_list_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = Harness(monkeypatch)

    rows = harness.rows(
        dataset="prefixes",
        filters=[_eq("cf_last_scan", None, "is_null"), _eq("locations", "citya")],
        select=["prefix", "vlan", "locations"],
    )

    assert rows == [
        {"prefix": "10.0.0.0/8", "namespace": "Global", "vlan": "10 mgmt", "locations": "CityA"}
    ]


@pytest.mark.parametrize("value", ["192.168.178.10", "192.168.178.10/24"])
def test_an_address_may_be_named_with_or_without_its_mask(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    harness = Harness(monkeypatch)

    rows = harness.rows(
        dataset="ip_addresses",
        filters=[_eq("address", value)],
        select=["address", "cf_last_scan"],
    )

    assert rows[0]["cf_last_scan"] == "2026-12-20"
    assert harness.calls == [("ips", {"address": [value]}, True)]
    assert harness.content_types == ["ipam.ipaddress"]


def test_a_value_that_is_no_address_is_refused_before_nautobot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = Harness(monkeypatch)

    out = harness.call(
        "query_dataset",
        dataset="ip_addresses",
        filters=[_eq("address", "printer")],
        select=["address"],
    )

    assert out.is_error and "valid IP address" in out.content
    assert harness.calls == []


@pytest.mark.parametrize("dataset", ["prefixes", "ip_addresses"])
def test_the_datasets_need_the_addresses_switch(
    monkeypatch: pytest.MonkeyPatch, dataset: str
) -> None:
    harness = Harness(monkeypatch, sharing=SharingPolicy(inventory=True, custom_fields=True))

    out = harness.call("query_dataset", dataset=dataset, select=["status"])

    assert out.is_error and "addresses" in out.content
    assert harness.calls == [] and harness.content_types == []


@pytest.mark.parametrize(
    ("field", "switch"), [("description", "content"), ("cf_last_scan", "custom_fields")]
)
def test_a_field_behind_its_own_switch(
    monkeypatch: pytest.MonkeyPatch, field: str, switch: str
) -> None:
    sharing = SharingPolicy(inventory=True, addresses=True)
    harness = Harness(monkeypatch, sharing=sharing)

    out = harness.call("query_dataset", dataset="prefixes", select=["prefix", field])

    assert out.is_error and switch in out.content
    assert harness.content_types == []


def test_without_the_permission_nothing_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = Harness(monkeypatch, holds=frozenset())

    out = harness.call("query_dataset", dataset="prefixes", select=["prefix"])

    assert out.is_error and harness.calls == []


def test_too_many_rows_say_how_to_narrow(monkeypatch: pytest.MonkeyPatch) -> None:
    out = Harness(monkeypatch, too_many=True).call(
        "query_dataset", dataset="ip_addresses", select=["address"]
    )

    assert out.is_error and "prefix" in out.content


@pytest.mark.parametrize(
    "arguments",
    [{"term": "core", "select": ["prefix"]}, {"metrics": [{"op": "count_devices"}]}],
)
def test_device_things_do_not_apply(
    monkeypatch: pytest.MonkeyPatch, arguments: dict[str, Any]
) -> None:
    out = Harness(monkeypatch).call("query_dataset", dataset="prefixes", **arguments)

    assert out.is_error and "failed unexpectedly" not in out.content


def test_the_description_lists_the_custom_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    out = Harness(monkeypatch).call("describe_query_dataset", dataset="prefixes")

    names = [f["name"] for f in json.loads(out.content)["fields"]]
    assert "cf_last_scan" in names and "device_name" not in names


# -- review of 2026-12-26: a prefix filter on addresses means "inside it" ----------------------


def _address(address: str, parent: str | None) -> dict[str, Any]:
    return {"address": address, "parent": {"prefix": parent} if parent else None, "tags": []}


@pytest.mark.parametrize(
    ("op", "value", "expected"),
    [
        ("eq", "10.0.0.0/8", ["10.0.0.1/8", "10.1.2.3/24"]),
        ("eq", "10.1.2.0/24", ["10.1.2.3/24"]),
        ("eq", "10.1.0.0/16", ["10.1.2.3/24"]),
        ("in", ["10.1.2.0/24", "192.168.0.0/16"], ["10.1.2.3/24", "192.168.1.1/24"]),
        ("ne", "10.0.0.0/8", ["192.168.1.1/24", "2001:db8::1/64"]),
        ("eq", "2001:DB8::/32", ["2001:db8::1/64"]),
    ],
)
def test_a_prefix_filter_includes_the_addresses_of_child_prefixes(
    monkeypatch: pytest.MonkeyPatch, op: str, value: object, expected: list[str]
) -> None:
    harness = Harness(monkeypatch)
    found = [
        _address("10.0.0.1/8", "10.0.0.0/8"),
        _address("10.1.2.3/24", "10.1.2.0/24"),
        _address("192.168.1.1/24", "192.168.1.0/24"),
        _address("2001:db8::1/64", None),
    ]

    async def read(_ctx: object, _filters: object, **_: Any) -> list[dict[str, Any]]:
        return found

    monkeypatch.setattr(ipam_loader, "list_ip_address_rows", read)

    rows = harness.rows(
        dataset="ip_addresses", filters=[_eq("prefix", value, op)], select=["address", "prefix"]
    )

    assert [row["address"] for row in rows] == expected

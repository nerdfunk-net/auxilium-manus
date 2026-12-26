"""Ask the Net: the dataset tools and their reader (doc/ai_toolchain/GENERIC_QUERY.md §66)."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from _ai_helpers import InMemoryResultBackend
from git import Actor, Repo

from services.ai_assistant import dataset_reader
from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.dataset_loading import common as dataset_common
from services.ai_assistant.dataset_loading import devices as dataset_devices_loader
from services.ai_assistant.dataset_reader import DbDatasetReader
from services.ai_assistant.providers.base import ToolCall
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.results.access import PERMISSION_CHECK_KEY, RESULT_STORE_KEY
from services.ai_assistant.results.store import ResultStore
from services.ai_assistant.tools.base import Toolbox, ToolContext
from services.ai_assistant.tools.dataset_terms import build_dataset_glossary_tools
from services.ai_assistant.tools.dataset_tools import DATASET_READER_KEY, build_dataset_tools
from services.datasets.query import DatasetError

ALL = frozenset({"git.files:read", "sources.nautobot:read", "device_data:read"})
REPOSITORY = {
    "name": "device-configs",
    "config_path_running": "{nautobot.location.name}/{device.name}.running.cfg",
    "config_path_startup": None,
    "backup_marker_key": "backup_checked",
}


def _row(name: str, location: str = "CityA") -> dict[str, Any]:
    return {
        "id": f"id-{name}",
        "name": name,
        "location": {"id": "l1", "name": location},
        "platform": {"name": "ios", "network_driver": "cisco_ios"},
        "location_path": location,
    }


class _Context:
    source_id = "nautobot"


class _Nautobot:
    def __init__(self) -> None:
        self.calls = 0

    async def context(self, *, isolated: bool = False) -> _Context:
        self.calls += 1
        return _Context()


class Harness:
    def __init__(
        self,
        root: Path,
        monkeypatch: pytest.MonkeyPatch,
        devices: list[dict[str, Any]],
        repository: dict[str, Any] = REPOSITORY,
        holds: frozenset[str] = ALL,
        sharing: SharingPolicy | None = None,
    ) -> None:
        self.name_filters: list[list[str] | None] = []

        self.custom_values: list[bool] = []
        self.detail_values: list[bool] = []
        self.type_values: list[bool] = []

        async def identities(
            _ctx: object,
            *,
            max_items: int,
            names: list[str] | None = None,
            custom_fields: bool = False,
            details: bool = False,
            device_type_custom_fields: bool = False,
        ) -> list[dict[str, Any]]:
            self.name_filters.append(names)
            self.custom_values.append(custom_fields)
            self.detail_values.append(details)
            self.type_values.append(device_type_custom_fields)
            return [d for d in devices if names is None or d["name"] in names]

        monkeypatch.setattr(dataset_common, "list_device_identities", identities)
        self.nautobot = _Nautobot()
        self.marker_reads: list[str] = []
        self.checkouts = 0
        self.rate_checks = 0

        @asynccontextmanager
        async def checkout(_repo: dict[str, Any]):
            self.checkouts += 1
            yield root

        def markers(key: str, names: list[str]) -> dict[str, datetime]:
            self.marker_reads.append(key)
            return {"r1": datetime.now(UTC) - timedelta(days=2, hours=1)}

        def rate() -> None:
            self.rate_checks += 1

        self.reader = DbDatasetReader(
            7,
            nautobot=self.nautobot,
            checkout=checkout,
            load_repositories=lambda: [repository],
            load_markers=markers,
            holds=lambda required: holds & frozenset(required),
            check_rate=rate,
        )

        async def permitted(required: frozenset[str]) -> bool:
            return required <= holds

        self.ctx = ToolContext(
            user_id=7,
            redactor=Redactor(),
            extras={
                DATASET_READER_KEY: self.reader,
                RESULT_STORE_KEY: ResultStore(InMemoryResultBackend()),
                PERMISSION_CHECK_KEY: permitted,
            },
            sharing=sharing or SharingPolicy(inventory=True, content=True),
        )

    def call(self, name: str, **arguments: Any):
        box = Toolbox((*build_dataset_tools(), *build_dataset_glossary_tools()), self.ctx)
        return asyncio.run(box.execute(ToolCall(id="1", name=name, input=arguments)))


@pytest.fixture
def root(tmp_path: Path) -> Path:
    repo = Repo.init(tmp_path)
    (tmp_path / "CityA").mkdir()
    (tmp_path / "CityA" / "r1.running.cfg").write_text("hostname r1")
    repo.index.add(["CityA/r1.running.cfg"])
    actor = Actor("t", "t@example.invalid")
    repo.index.commit("c", author=actor, committer=actor)
    repo.close()
    return tmp_path


def test_a_query_answers_with_both_dates(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = Harness(root, monkeypatch, [_row("r1"), _row("r2")])

    out = harness.call(
        "query_dataset",
        dataset="config_backups",
        filters=[{"field": "device_name", "op": "eq", "value": "r1"}],
        select=["has_backup", "age_days", "checked_age_days"],
    )

    assert not out.is_error, out.content
    assert json.loads(out.content)["rows"] == [
        {"has_backup": True, "age_days": 0, "checked_age_days": 2}
    ]
    assert harness.ctx.audit_refs == {
        "nautobot:nautobot",
        "config-search:device-configs",
        "config:id-r1",
    }
    assert harness.rate_checks == 1


@pytest.mark.parametrize(
    ("holds", "sharing", "needle"),
    [
        (ALL - {"git.files:read"}, None, "git.files:read"),
        (ALL - {"sources.nautobot:read"}, None, "sources.nautobot:read"),
        (ALL - {"device_data:read"}, None, "device_data:read"),
        (ALL, SharingPolicy(inventory=False, content=True), "inventory"),
        (ALL, SharingPolicy(inventory=True, content=False), "content"),
    ],
)
def test_a_refused_query_reads_nothing(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    holds: frozenset[str],
    sharing: SharingPolicy | None,
    needle: str,
) -> None:
    harness = Harness(root, monkeypatch, [_row("r1")], holds=holds, sharing=sharing)

    out = harness.call(
        "query_dataset", dataset="config_backups", select=["device_name", "last_checked"]
    )

    assert out.is_error
    assert needle in out.content
    assert (harness.nautobot.calls, harness.checkouts, harness.marker_reads) == (0, 0, [])
    assert harness.ctx.audit_refs == set()


def test_only_what_the_query_needs_is_loaded(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = Harness(root, monkeypatch, [_row("r1")])

    harness.call("query_dataset", dataset="config_backups", select=["device_name"])

    assert (harness.checkouts, harness.marker_reads) == (0, [])


def test_a_repository_without_a_marker_key_says_so(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = Harness(
        root, monkeypatch, [_row("r1")], repository=REPOSITORY | {"backup_marker_key": None}
    )

    out = harness.call("query_dataset", dataset="config_backups", select=["last_checked"])

    assert "no backup marker key" in json.loads(out.content)["note"]
    assert harness.marker_reads == []


def test_devices_that_share_a_name_get_no_marker(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    devices = [_row("r1"), _row("r1", "CityB") | {"id": "other"}]
    harness = Harness(root, monkeypatch, devices)

    out = harness.call("query_dataset", dataset="config_backups", select=["last_checked"])

    body = json.loads(out.content)
    assert [r["last_checked"] for r in body["rows"]] == [None, None]
    assert "share their name" in body["note"]


def test_a_large_result_is_stored_behind_a_handle(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = Harness(root, monkeypatch, [_row(f"r{i}") for i in range(30)])

    out = harness.call("query_dataset", dataset="config_backups", select=["device_name"])

    body = json.loads(out.content)
    assert (body["total_rows"], len(body["rows"])) == (30, 20)
    assert body["handle"].startswith("res_")


def test_too_many_rows_is_an_error_before_a_repository_is_read(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = Harness(root, monkeypatch, [_row(f"r{i}") for i in range(5001)])

    out = harness.call("query_dataset", dataset="config_backups", select=["has_backup"])

    assert out.is_error
    assert "5001 rows" in out.content
    assert harness.checkouts == 0


def test_the_catalogue_follows_the_permissions(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    viewer = Harness(root, monkeypatch, [], holds=ALL - {"device_data:read"})
    nobody = Harness(root, monkeypatch, [], holds=frozenset())

    listed = json.loads(viewer.call("list_query_datasets").content)["datasets"]
    described = json.loads(viewer.call("describe_query_dataset", dataset="config_backups").content)[
        "fields"
    ]

    assert [d["dataset"] for d in listed] == [
        "config_backups",
        "devices",
        "prefixes",
        "ip_addresses",
    ]
    assert {f["name"] for f in described if not f["you_may_read"]} == {
        "last_checked",
        "checked_age_days",
    }
    assert json.loads(nobody.call("list_query_datasets").content)["datasets"] == []
    assert nobody.call("describe_query_dataset", dataset="config_backups").is_error


class _Rbac:
    def __init__(self, _db: object) -> None:
        pass

    def has_permission(self, _user_id: int, resource: str, _action: str) -> bool:
        return resource == "git.files"


class _Session:
    def __enter__(self) -> object:
        return object()

    def __exit__(self, *_: object) -> None:
        pass


def test_permissions_are_asked_of_the_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dataset_reader, "RBACService", _Rbac)
    monkeypatch.setattr(dataset_reader, "SessionLocal", _Session)

    held = asyncio.run(DbDatasetReader(7).held_permissions({"git.files:read", "device_data:read"}))

    assert held == {"git.files:read"}


def test_an_unknown_dataset_is_refused_before_anything_is_read() -> None:
    reader = DbDatasetReader(7, check_rate=lambda: pytest.fail("charged"))

    with pytest.raises(DatasetError):
        asyncio.run(reader.load("users", set()))


# -- review findings ------------------------------------------------------------------------------


def _commit_file(root: Path, name: str) -> None:
    repo = Repo(root)
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text("x")
    repo.index.add([name])
    actor = Actor("t", "t@example.invalid")
    repo.index.commit("c", author=actor, committer=actor)
    repo.close()


def _has_backup(harness: Harness) -> dict[str, Any]:
    out = harness.call("query_dataset", dataset="config_backups", select=["has_backup"])
    assert not out.is_error, out.content
    return json.loads(out.content)


@pytest.mark.parametrize(
    ("template", "filename"),
    [
        ("{device.primary_ip4}.cfg", "10.0.0.1.cfg"),
        ("{nautobot.serial}.cfg", "SN1.cfg"),
        ("{nautobot.primary_ip4.address}.cfg", "10.0.0.1/24.cfg"),
    ],
)
def test_path_templates_get_the_address_and_serial(
    root: Path, monkeypatch: pytest.MonkeyPatch, template: str, filename: str
) -> None:
    _commit_file(root, filename)
    device = _row("r1") | {"serial": "SN1", "primary_ip4": {"address": "10.0.0.1/24"}}
    harness = Harness(
        root, monkeypatch, [device], repository=REPOSITORY | {"config_path_running": template}
    )

    assert _has_backup(harness)["rows"] == [{"has_backup": True}]


@pytest.mark.parametrize("template", ["{device.primary_ip4}.cfg", "{nautobot.rack.name}.cfg"])
def test_a_placeholder_without_a_value_is_unknown_and_said_so(
    root: Path, monkeypatch: pytest.MonkeyPatch, template: str
) -> None:
    _commit_file(root, "cfg")  # what an empty address used to render to
    harness = Harness(
        root, monkeypatch, [_row("r1")], repository=REPOSITORY | {"config_path_running": template}
    )

    body = _has_backup(harness)

    assert body["rows"] == [{"has_backup": None}]
    assert "unknown" in body["note"]


@pytest.mark.parametrize(
    ("key", "stored"),
    [("backup:checked", "backup:checked"), ("seen_{nautobot.location.name}", "seen_City:A")],
)
def test_the_marker_key_is_read_as_store_in_db_writes_it(
    root: Path, monkeypatch: pytest.MonkeyPatch, key: str, stored: str
) -> None:
    harness = Harness(
        root,
        monkeypatch,
        [_row("r1", "City:A")],
        repository=REPOSITORY | {"backup_marker_key": key},
    )

    harness.call("query_dataset", dataset="config_backups", select=["last_checked"])

    assert harness.marker_reads == [stored]


@pytest.mark.parametrize(
    "condition",
    [
        {"field": "device_name", "op": "eq", "value": "r7"},
        {"field": "device_name", "op": "in", "value": ["r7"]},
    ],
)
def test_a_named_device_is_loaded_alone_even_in_a_large_inventory(
    root: Path, monkeypatch: pytest.MonkeyPatch, condition: dict[str, Any]
) -> None:
    harness = Harness(root, monkeypatch, [_row(f"r{i}") for i in range(6000)])

    out = harness.call(
        "query_dataset", dataset="config_backups", filters=[condition], select=["device_name"]
    )

    assert json.loads(out.content)["rows"] == [{"device_name": "r7"}]
    assert harness.name_filters == [["r7"]]


def test_contradicting_name_filters_read_no_device(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = Harness(root, monkeypatch, [_row("r1")])

    out = harness.call(
        "query_dataset",
        dataset="config_backups",
        filters=[
            {"field": "device_name", "op": "eq", "value": "r1"},
            {"field": "device_name", "op": "eq", "value": "r2"},
        ],
    )

    assert json.loads(out.content)["rows"] == []
    assert harness.name_filters == []


def test_no_text_calls_the_last_change_the_last_backup() -> None:
    description = next(t for t in build_dataset_tools() if t.name == "query_dataset").description
    playbooks = Path(__file__).parents[2] / "services/ai_assistant/knowledge/playbooks"
    config = (playbooks / "config-backup-or-live.md").read_text()
    status = (playbooks / "backup-status-of-devices.md").read_text()

    assert "last backed up" not in description
    assert "query_dataset" in config and "last change" in config
    assert "`has_backup` is_null" in status


# -- the devices dataset --------------------------------------------------------------------------

EOS = {"key": "eos", "label": "End of Support", "type": "date", "description": "", "choices": []}


def _custom_harness(root: Path, monkeypatch: pytest.MonkeyPatch, **over: Any) -> Harness:
    async def definitions(_ctx: object, _content_type: str) -> list[dict[str, Any]]:
        definitions_read.append(True)
        return [EOS]

    definitions_read: list[bool] = []
    monkeypatch.setattr(dataset_reader, "list_custom_fields", definitions)
    over.setdefault("sharing", SharingPolicy(inventory=True, custom_fields=True, content=False))
    device = _row("r1") | {"_custom_field_data": {"eos": "2000-01-01"}}
    harness = Harness(root, monkeypatch, [device], **over)
    harness.definitions_read = definitions_read
    return harness


def test_devices_past_end_of_support(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = _custom_harness(root, monkeypatch, holds=frozenset({"sources.nautobot:read"}))

    out = harness.call(
        "query_dataset",
        dataset="devices",
        filters=[{"field": "cf_eos", "op": "lt", "value": "today"}],
        select=["device_name", "cf_eos"],
    )

    assert not out.is_error, out.content
    assert json.loads(out.content)["rows"] == [{"device_name": "r1", "cf_eos": "2000-01-01"}]
    assert (harness.checkouts, harness.custom_values) == (0, [True])
    assert harness.ctx.audit_refs == {"nautobot:nautobot"}


@pytest.mark.parametrize(
    ("holds", "sharing"),
    [
        (frozenset(), None),
        (ALL, SharingPolicy(inventory=False, custom_fields=True)),
    ],
)
def test_without_the_base_rights_not_even_the_definitions_are_read(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    holds: frozenset[str],
    sharing: SharingPolicy | None,
) -> None:
    over: dict[str, Any] = {"holds": holds}
    if sharing:
        over["sharing"] = sharing
    harness = _custom_harness(root, monkeypatch, **over)

    out = harness.call("query_dataset", dataset="devices", select=["device_name"])

    assert out.is_error
    assert (harness.definitions_read, harness.nautobot.calls) == ([], 0)


def test_definitions_are_not_read_without_the_custom_field_switch(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = _custom_harness(root, monkeypatch, sharing=SharingPolicy(inventory=True))

    out = harness.call("describe_query_dataset", dataset="devices")

    body = json.loads(out.content)
    assert "cf_" not in json.dumps(body["fields"])
    assert "custom field" in body["note"]
    assert harness.definitions_read == []


# -- glossary terms --------------------------------------------------------------------------------

NOT_LAB = {
    "logic": "AND",
    "conditions": [{"field": "all_devices", "operator": "equals", "value": "true"}],
    "groups": [
        {
            "logic": "AND",
            "negate": True,
            "conditions": [{"field": "location", "operator": "equals", "value": "CityB"}],
        }
    ],
}


class _Inventory:
    """The glossary and the filter evaluation of ``DbInventoryReader``."""

    def __init__(self, filter_: dict[str, Any] = NOT_LAB, ids: tuple[str, ...] = ("id-r1",)):
        self.filter = filter_
        self.ids = ids
        self.evaluated = 0

    async def lookup(self, term: str) -> list[dict[str, Any]]:
        if term != "not-lab":
            return []
        return [{"term": "not-lab", "aliases": [], "payload": self.filter}]

    async def suggest(self, _term: str) -> list[str]:
        return ["not-lab"]

    async def field_values(self, _field: str) -> list[dict[str, str]]:
        return [{"value": "CityB", "label": "CityB"}]

    async def preview_operations(self, _operations: list[Any]) -> list[dict[str, Any]]:
        self.evaluated += 1
        return [{"id": i, "name": i.removeprefix("id-")} for i in self.ids]


def _term_harness(
    root: Path, monkeypatch: pytest.MonkeyPatch, inventory: _Inventory, **over: Any
) -> Harness:
    harness = Harness(root, monkeypatch, [_row("r1"), _row("r2")], **over)

    async def no_custom_fields(_ctx: object, _content_type: str) -> list[dict[str, Any]]:
        return []

    monkeypatch.setattr(dataset_reader, "list_custom_fields", no_custom_fields)

    async def reader() -> _Inventory:
        return inventory

    harness.reader.inventory = reader  # type: ignore[method-assign]
    return harness


def _with_term(harness: Harness, term: str = "not-lab"):
    return harness.call("query_dataset", dataset="devices", term=term, select=["device_name"])


def test_a_glossary_term_restricts_the_rows(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = _term_harness(root, monkeypatch, _Inventory())

    body = json.loads(_with_term(harness).content)

    assert body["rows"] == [{"device_name": "r1"}]
    assert "not-lab" in body["note"]
    assert harness.name_filters == [["r1"]]


def test_an_unknown_term_offers_the_close_ones(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = _term_harness(root, monkeypatch, _Inventory())

    out = _with_term(harness, "notlab")

    assert out.is_error and "not-lab" in out.content
    assert harness.name_filters == []


@pytest.mark.parametrize(
    "condition",
    [
        {"field": "cf_net", "operator": "equals", "value": "lab"},
        {"field": "ip_address", "operator": "equals", "value": "10.0.0.1"},
    ],
)
def test_a_term_over_unshared_data_is_not_evaluated(
    root: Path, monkeypatch: pytest.MonkeyPatch, condition: dict[str, str]
) -> None:
    inventory = _Inventory({"logic": "AND", "conditions": [condition], "groups": []})
    harness = _term_harness(root, monkeypatch, inventory, sharing=SharingPolicy(inventory=True))

    out = _with_term(harness)

    assert out.is_error
    assert (inventory.evaluated, harness.name_filters) == (0, [])


def test_a_term_that_selects_nothing_reads_no_device(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = _term_harness(root, monkeypatch, _Inventory(ids=()))

    body = json.loads(_with_term(harness).content)

    assert body["rows"] == []
    assert harness.name_filters == []


def test_get_glossary_says_what_a_term_selects(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = _term_harness(root, monkeypatch, _Inventory())

    found = json.loads(harness.call("get_glossary", term="not-lab").content)
    missing = json.loads(harness.call("get_glossary", term="nolab").content)

    assert "CityB" in found["entries"][0]["selects"]
    assert missing["did_you_mean"] == ["not-lab"]


# -- second review ----------------------------------------------------------------------


def test_describe_needs_the_inventory_switch(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = _custom_harness(root, monkeypatch, sharing=SharingPolicy(custom_fields=True))

    out = harness.call("describe_query_dataset", dataset="devices")

    assert out.is_error and "inventory" in out.content
    assert (harness.definitions_read, harness.nautobot.calls, harness.rate_checks) == ([], 0, 0)


def test_describe_records_the_source_and_spends_the_budget(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = _custom_harness(root, monkeypatch)

    harness.call("describe_query_dataset", dataset="devices")

    assert harness.ctx.audit_refs == {"nautobot:nautobot"}
    assert harness.rate_checks == 1


@pytest.mark.parametrize(
    ("select", "sharing", "needle"),
    [
        (["cf_eos"], SharingPolicy(inventory=True), "custom_fields"),
        (["serial"], SharingPolicy(inventory=True, custom_fields=True), "addresses"),
    ],
)
def test_a_refused_field_of_devices_reads_nothing(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    select: list[str],
    sharing: SharingPolicy,
    needle: str,
) -> None:
    harness = _custom_harness(root, monkeypatch, sharing=sharing)

    out = harness.call("query_dataset", dataset="devices", select=select)

    assert out.is_error and needle in out.content
    assert (harness.definitions_read, harness.nautobot.calls, harness.rate_checks) == ([], 0, 0)


def test_standard_fields_need_no_definitions(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = _custom_harness(root, monkeypatch)

    out = harness.call("query_dataset", dataset="devices", select=["device_name"])

    assert not out.is_error, out.content
    assert (harness.definitions_read, harness.rate_checks) == ([], 1)


def test_the_definitions_are_read_once_per_chat(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = _custom_harness(root, monkeypatch)

    harness.call("query_dataset", dataset="devices", select=["cf_eos"])
    harness.call("query_dataset", dataset="devices", select=["cf_eos"])

    assert harness.definitions_read == [True] * 3  # device, device type, location


def test_get_glossary_marks_a_stale_entry(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Renamed(_Inventory):
        async def field_values(self, _field: str) -> list[dict[str, str]]:
            return [{"value": "CityC", "label": "CityC"}]

    harness = _term_harness(root, monkeypatch, Renamed())

    entry = json.loads(harness.call("get_glossary", term="not-lab").content)["entries"][0]

    assert entry["stale"] is True and "selects" not in entry


def test_a_custom_value_that_cannot_be_read_is_said_so(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = _custom_harness(root, monkeypatch)

    async def numbers(_ctx: object, _content_type: str) -> list[dict[str, Any]]:
        return [EOS | {"key": "eos", "type": "integer"}]

    monkeypatch.setattr(dataset_reader, "list_custom_fields", numbers)

    out = harness.call("query_dataset", dataset="devices", select=["cf_eos"])

    assert "cf_eos" in json.loads(out.content)["note"]


@pytest.mark.parametrize(("column", "expected"), [("rack", True), ("location", False)])
def test_further_attributes_are_loaded_only_when_the_query_uses_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, column: str, expected: bool
) -> None:
    harness = Harness(tmp_path, monkeypatch, [{"id": "d1", "name": "r1"}])

    out = harness.call("query_dataset", dataset="devices", select=["device_name", column])

    assert not out.is_error
    assert harness.detail_values == [expected]


def _typed_harness(root: Path, monkeypatch: pytest.MonkeyPatch) -> Harness:
    async def definitions(_ctx: object, content_type: str) -> list[dict[str, Any]]:
        return [EOS]

    async def locations(_ctx: object) -> dict[str, dict[str, Any]]:
        location_reads.append(True)
        return {"l1": {"name": "CityA", "parent": None, "_custom_field_data": {"eos": None}}}

    location_reads: list[bool] = []
    monkeypatch.setattr(dataset_reader, "list_custom_fields", definitions)
    monkeypatch.setattr(dataset_devices_loader, "list_location_custom_values", locations)
    device = _row("r1") | {
        "location": {"id": "l1"},
        "device_type": {"model": "m", "_custom_field_data": {"eos": "2027-01-01"}},
    }
    sharing = SharingPolicy(inventory=True, custom_fields=True)
    harness = Harness(root, monkeypatch, [device], sharing=sharing)
    harness.location_reads = location_reads
    return harness


def test_a_device_type_value_is_read_and_the_other_places_are_named(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = _typed_harness(root, monkeypatch)

    out = harness.call(
        "query_dataset", dataset="devices", select=["device_name", "device_type_cf_eos"]
    )

    assert not out.is_error, out.content
    body = json.loads(out.content)
    assert body["rows"] == [{"device_name": "r1", "device_type_cf_eos": "2027-01-01"}]
    assert "cf_eos, location_cf_eos" in body["note"]
    assert (harness.type_values, harness.location_reads) == ([True], [])


def test_a_location_value_comes_with_the_location_it_is_from(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = _typed_harness(root, monkeypatch)

    out = harness.call(
        "query_dataset", dataset="devices", select=["device_name", "location_cf_eos"]
    )

    assert not out.is_error, out.content
    assert set(json.loads(out.content)["rows"][0]) == {
        "device_name",
        "location_cf_eos",
        "location_cf_eos__from",
    }
    assert (harness.type_values, harness.location_reads) == ([False], [True])

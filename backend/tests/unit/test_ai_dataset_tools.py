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
from services.ai_assistant.dataset_reader import DbDatasetReader
from services.ai_assistant.providers.base import ToolCall
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.results.access import PERMISSION_CHECK_KEY, RESULT_STORE_KEY
from services.ai_assistant.results.store import ResultStore
from services.ai_assistant.tools.base import Toolbox, ToolContext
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

        async def identities(
            _ctx: object, *, max_items: int, names: list[str] | None = None
        ) -> list[dict[str, Any]]:
            self.name_filters.append(names)
            return [d for d in devices if names is None or d["name"] in names]

        monkeypatch.setattr(dataset_reader, "list_device_identities", identities)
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
        box = Toolbox(build_dataset_tools(), self.ctx)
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

    assert [d["dataset"] for d in listed] == ["config_backups"]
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

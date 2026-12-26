"""The generic dataset layer (doc/ai_toolchain/GENERIC_QUERY.md §66): gates, rows, git history."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from git import Actor, Repo

from models.reports import Filter, Metric, OrderBy, ReportQuery
from services.datasets import config_backups, git_history
from services.datasets.config_backups import CONFIG_BACKUPS, InventoryDevice
from services.datasets.definition import DatasetDef, FieldDef
from services.datasets.git_history import newest_commit_times
from services.datasets.query import DatasetError, FieldRefusedError, resolve, run

ALL = frozenset({"git.files:read", "sources.nautobot:read", "device_data:read"})
BASE = frozenset({"git.files:read", "sources.nautobot:read"})
SHARES = frozenset({"inventory", "content"})
NOW = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)


def _query(**over: object) -> ReportQuery:
    return ReportQuery(source="datasets", dataset="config_backups", **over)


def _resolve(query: ReportQuery, holds: frozenset[str] = ALL, shares: frozenset[str] = SHARES):
    return resolve(CONFIG_BACKUPS, query, holds=holds, shares=shares)


# -- gates ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("missing", sorted(BASE))
def test_every_base_permission_is_needed(missing: str) -> None:
    with pytest.raises(FieldRefusedError, match=missing):
        _resolve(_query(select=["device_name"]), holds=ALL - {missing})


@pytest.mark.parametrize(
    "query",
    [
        _query(select=["last_checked"]),
        _query(filters=[Filter(field="checked_age_days", op="gt", value=7)], select=["kind"]),
        _query(metrics=[Metric(op="count")], group_by=["last_checked"]),
        _query(metrics=[Metric(op="max", field="checked_age_days")]),
        _query(select=["last_checked"], order_by=[OrderBy(key="last_checked")]),
    ],
)
def test_a_named_field_without_its_permission_refuses_the_whole_query(query: ReportQuery) -> None:
    with pytest.raises(FieldRefusedError, match="device_data:read"):
        _resolve(query, holds=BASE)


def test_the_inventory_switch_is_needed_for_any_query() -> None:
    with pytest.raises(FieldRefusedError, match="inventory"):
        _resolve(_query(metrics=[Metric(op="count")]), shares=frozenset({"content"}))


def test_a_filter_on_a_content_field_needs_the_content_switch() -> None:
    query = _query(
        filters=[Filter(field="has_backup", op="eq", value=False)], select=["device_name"]
    )
    with pytest.raises(FieldRefusedError, match="content"):
        _resolve(query, shares=frozenset({"inventory"}))


def test_an_empty_select_returns_the_readable_fields_and_names_the_omitted_ones() -> None:
    resolved = _resolve(_query(), holds=BASE)

    assert "last_checked" not in resolved.query.select
    assert "last_changed" in resolved.query.select
    assert set(resolved.omitted) == {"last_checked", "checked_age_days"}
    assert "device_data:read" not in resolved.permissions


def test_the_resolved_query_records_what_it_read() -> None:
    resolved = _resolve(_query(select=["device_name", "last_checked"]))

    assert resolved.permissions == ALL
    assert resolved.sharing == SHARES


def test_an_unknown_field_is_refused() -> None:
    with pytest.raises(DatasetError, match="unknown field"):
        _resolve(_query(select=["password"]))


# -- rows -----------------------------------------------------------------------------------------


def _device(name: str, location: str = "CityA", device_id: str = "") -> InventoryDevice:
    return InventoryDevice(device_id or f"id-{name}", name, location, "ios")


def test_rows_cover_devices_without_a_backup() -> None:
    devices = [_device("r1"), _device("r2")]
    files = {("id-r1", "running"): (True, NOW - timedelta(days=10, hours=3))}
    markers = {"id-r1": NOW - timedelta(days=1)}

    rows = config_backups.build_rows(
        devices, ["running"], "repo", files=files, markers=markers, now=NOW
    )

    first, second = rows
    assert (first["has_backup"], first["age_days"], first["checked_age_days"]) == (True, 10, 1)
    assert (second["has_backup"], second["last_changed"], second["last_checked"]) == (
        None,
        None,
        None,
    )


def test_a_missing_file_is_false_and_an_unrenderable_path_is_unknown() -> None:
    devices = [_device("r1"), _device("r2")]
    files = {("id-r1", "running"): (False, None)}

    rows = config_backups.build_rows(devices, ["running"], "repo", files=files, markers={}, now=NOW)

    assert [row["has_backup"] for row in rows] == [False, None]


def test_the_query_runs_over_the_rows() -> None:
    rows = config_backups.build_rows(
        [_device("r1"), _device("r2", "CityB")],
        ["running"],
        "repo",
        files={("id-r1", "running"): (True, NOW), ("id-r2", "running"): (False, None)},
        markers={},
        now=NOW,
    )
    query = _query(
        filters=[Filter(field="has_backup", op="eq", value=False)],
        group_by=["location"],
        metrics=[Metric(op="count_devices", alias="devices")],
    )

    result = run(CONFIG_BACKUPS, _resolve(query), rows)

    assert result.rows == [["CityB", 1]]


def test_scan_reports_files_and_their_last_change(tmp_path: Path) -> None:
    _commit(tmp_path, {"CityA/r1.cfg": "a"}, days_ago=10)
    paths = {
        ("id-r1", "running"): "CityA/r1.cfg",
        ("id-r2", "running"): "CityA/r2.cfg",
        ("id-r3", "running"): "../escape",
    }

    found = config_backups.scan_files(tmp_path, paths)

    assert found[("id-r1", "running")][0] is True
    assert found[("id-r1", "running")][1] is not None
    assert found[("id-r2", "running")] == (False, None)
    assert ("id-r3", "running") not in found


# -- git history ----------------------------------------------------------------------------------


def _commit(root: Path, files: dict[str, str], *, days_ago: int) -> None:
    repo = Repo.init(root)
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    repo.index.add(list(files))
    when = f"{int((NOW - timedelta(days=days_ago)).timestamp())} +0000"
    actor = Actor("t", "t@example.invalid")
    repo.index.commit("c", author=actor, committer=actor, commit_date=when, author_date=when)
    repo.close()


def test_the_newest_commit_of_each_path_is_found_in_one_walk(tmp_path: Path) -> None:
    _commit(tmp_path, {"a b/r1.cfg": "1", "a b/r2.cfg": "1"}, days_ago=20)
    _commit(tmp_path, {"a b/r1.cfg": "2"}, days_ago=5)

    times = newest_commit_times(tmp_path, ["a b/r1.cfg", "a b/r2.cfg", "a b/none.cfg"])

    assert times["a b/r1.cfg"] == NOW - timedelta(days=5)
    assert times["a b/r2.cfg"] == NOW - timedelta(days=20)
    assert "a b/none.cfg" not in times


def test_a_directory_that_is_no_repository_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(Exception):  # noqa: B017 - GitPython's own error type
        newest_commit_times(tmp_path, ["x"])


class _Process:
    def __init__(self, *_args: object, **kwargs: object) -> None:
        self.kwargs = kwargs
        self.stdout = iter([b"\x01not-a-number\n"])
        self.returncode = None
        self.events: list[str] = []
        _Process.last = self

    def poll(self) -> int | None:
        return self.returncode

    def kill(self) -> None:
        self.events.append("kill")
        self.returncode = -9

    def wait(self) -> int:
        self.events.append("wait")
        return self.returncode or 0


def test_the_git_process_is_reaped_when_reading_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _commit(tmp_path, {"r1.cfg": "1"}, days_ago=1)
    monkeypatch.setattr(git_history.subprocess, "Popen", _Process)

    with pytest.raises(ValueError):
        newest_commit_times(tmp_path, ["r1.cfg"])

    assert _Process.last.events == ["kill", "wait"]
    assert _Process.last.kwargs["stderr"] == git_history.subprocess.DEVNULL


def test_a_dataset_with_nothing_to_show_refuses_an_empty_select() -> None:
    hidden = DatasetDef(
        name="x",
        label="x",
        description="x",
        base_permissions=frozenset(),
        base_sharing=frozenset(),
        fields=(FieldDef("secret", "string", "x", "content", "a:read"),),
        max_rows=1,
    )

    with pytest.raises(FieldRefusedError):
        resolve(hidden, _query(), holds=frozenset(), shares=frozenset())

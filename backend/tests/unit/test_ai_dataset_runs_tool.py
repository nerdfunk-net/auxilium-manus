"""The dataset ``runs`` through ``query_dataset``: gates first, then reads (§66.19)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from git import Repo

from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.dataset_loading import common as dataset_common
from services.ai_assistant.tools import dataset_tools
from services.ai_assistant.tools.base import ToolOutput
from services.datasets import runs
from tests.unit.test_ai_dataset_tools import ALL, REPOSITORY, Harness, _row

HOLDS = ALL | {"workflow_runs:read"}
ERROR = {
    "node_id": "cmd",
    "code": "connect_failed",
    "message": "password hunter2 rejected",
    "occurred_at": "2026-12-19T10:00:00",
    "failure": {"phase": "connect", "kind": "auth_failed", "hint": "check_credentials"},
}


def _run() -> runs.RunSeen:
    device = {"name": "r1", "status": "failed", "errors": [ERROR]}
    step = runs.step_seen(
        node_id="cmd",
        step_type="run-command",
        name="Show run",
        status="partial",
        failure=None,
        error_message=None,
        output={"outcomes": {"failure": {"devices": {"id-r1": device}}}},
    )
    return runs.RunSeen(
        run_id=41,
        workflow_id=1,
        workflow="Get Backups",
        trigger="scheduled",
        status="success",
        started=datetime.now(UTC),
        rank=1,
        error_category=None,
        steps=(step,),
        edges=(),
        marker_nodes=frozenset({"store"}),
    )


class RunsHarness(Harness):
    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch, **over: Any) -> None:
        over.setdefault("holds", HOLDS)
        super().__init__(root, monkeypatch, [_row("r1"), _row("r2")], **over)
        self.monkeypatch = monkeypatch
        self.scopes: list[tuple[runs.RunScope, Any]] = []

        def history(scope: runs.RunScope, keys: Any) -> list[runs.RunSeen]:
            self.scopes.append((scope, keys))
            return [_run()]

        self.reader._load_history = history

    def rows(self, **arguments: Any) -> list[dict[str, Any]]:
        out = self.call("query_dataset", dataset="runs", **arguments)
        assert not out.is_error, out.content
        return json.loads(out.content)["rows"]


def _by_name(name: str) -> list[dict[str, Any]]:
    return [{"field": "device_name", "op": "eq", "value": name}]


def test_why_a_device_failed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = RunsHarness(tmp_path, monkeypatch)

    rows = harness.rows(
        filters=_by_name("r1"),
        select=["participation", "failed_step", "failure_kind", "failure_hint"],
    )

    assert rows == [["failed", "Show run", "auth_failed", "check_credentials"]] or rows == [
        {
            "participation": "failed",
            "failed_step": "Show run",
            "failure_kind": "auth_failed",
            "failure_hint": "check_credentials",
        }
    ]
    assert harness.name_filters == [["r1"]]
    assert harness.scopes[0][1] is None  # no repository read for a query without backup fields
    assert {"run:41", "nautobot:nautobot", "device:id-r1"} <= harness.ctx.audit_refs


def test_run_filters_narrow_what_is_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = RunsHarness(tmp_path, monkeypatch)

    harness.rows(filters=[{"field": "backup_workflow", "op": "eq", "value": True}])

    assert harness.scopes == [(runs.RunScope(backup_workflow=True), frozenset({"backup_checked"}))]


@pytest.mark.parametrize(
    ("holds", "sharing", "arguments", "needs"),
    [
        (HOLDS - {"workflow_runs:read"}, None, {}, "workflow_runs:read"),
        (HOLDS - {"sources.nautobot:read"}, None, {}, "sources.nautobot:read"),
        (HOLDS, SharingPolicy(inventory=False, content=True), {}, "inventory"),
        (
            HOLDS - {"git.files:read"},
            None,
            {"filters": [{"field": "backup_workflow", "op": "eq", "value": True}]},
            "git.files:read",
        ),
        (
            HOLDS,
            SharingPolicy(inventory=True, content=False),
            {"select": ["failure_message"]},
            "content",
        ),
        (
            HOLDS,
            SharingPolicy(inventory=True, content=False),
            {"filters": [{"field": "failure_code", "op": "eq", "value": "x"}]},
            "content",
        ),
    ],
)
def test_a_missing_right_reads_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    holds: frozenset[str],
    sharing: SharingPolicy | None,
    arguments: dict[str, Any],
    needs: str,
) -> None:
    harness = RunsHarness(tmp_path, monkeypatch, holds=holds, sharing=sharing)

    out = harness.call("query_dataset", dataset="runs", **arguments)

    assert out.is_error and needs in out.content
    assert (harness.scopes, harness.name_filters, harness.rate_checks) == ([], [], 0)


def test_an_empty_select_leaves_the_refused_fields_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = RunsHarness(
        tmp_path,
        monkeypatch,
        holds=HOLDS - {"git.files:read"},
        sharing=SharingPolicy(inventory=True, content=False),
    )

    out = harness.call("query_dataset", dataset="runs", filters=_by_name("r1"))

    assert not out.is_error
    assert "hunter2" not in out.content and "connect_failed" not in out.content
    assert "stored_backup_marker needs the permission git.files:read" in out.content


def test_without_a_marker_key_a_backup_filter_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = RunsHarness(
        tmp_path, monkeypatch, repository=REPOSITORY | {"backup_marker_key": None}
    )

    out = harness.call(
        "query_dataset",
        dataset="runs",
        filters=[{"field": "backup_workflow", "op": "eq", "value": True}],
    )

    assert out.is_error and "marker key" in out.content
    assert harness.scopes == []


def test_a_message_is_redacted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = RunsHarness(tmp_path, monkeypatch)

    out = harness.call(
        "query_dataset", dataset="runs", filters=_by_name("r1"), select=["failure_message"]
    )

    assert not out.is_error and "hunter2" not in out.content


def test_the_catalogue_lists_runs_only_with_the_permission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def names(holds: frozenset[str]) -> set[str]:
        out = RunsHarness(tmp_path, monkeypatch, holds=holds).call("list_query_datasets")
        return {d["dataset"] for d in json.loads(out.content)["datasets"]}

    assert "runs" in names(HOLDS)
    assert "runs" not in names(ALL)


def test_a_filtered_question_over_a_large_inventory_is_answered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    devices = [_row(f"r{n}") for n in range(runs.MAX_ROWS)]
    harness = RunsHarness(tmp_path, monkeypatch)
    harness.reader._load_history = lambda scope, keys: [_run(), _run()]

    async def identities(_ctx: object, **_: Any) -> list[dict[str, Any]]:
        return devices

    monkeypatch.setattr(dataset_common, "list_device_identities", identities)

    rows = harness.rows(
        filters=[{"field": "participation", "op": "eq", "value": "failed"}],
        select=["failed_step"],
    )
    unfiltered = harness.call("query_dataset", dataset="runs")

    assert len(rows) == 2
    assert unfiltered.is_error and "rows match" in unfiltered.content


# -- config_backups says when the last backup run failed -----------------------------------------


def _backup_run(
    run_id: int,
    *,
    failed: bool,
    stored: bool = False,
    status: str = "success",
    workflow_id: int = 1,
    day: int = 27,
) -> runs.RunSeen:
    error = ERROR if failed else None
    device = {"name": "r1", "status": "failed" if failed else "ok", "errors": [error][:failed]}
    outcome = "failure" if failed else "success"
    steps = [
        runs.step_seen(
            node_id="cmd",
            step_type="get-device-configs",
            name="Get Configs",
            status="partial" if failed else "success",
            failure=None,
            error_message=None,
            output={"outcomes": {outcome: {"devices": {"id-r1": device}}}},
        )
    ]
    if stored:
        steps.append(
            runs.step_seen(
                node_id="store",
                step_type="store-in-db",
                name="Store in DB",
                status="success",
                failure=None,
                error_message=None,
                output={"outcomes": {"success": {"devices": {"id-r1": {"name": "r1"}}}}},
            )
        )
    return runs.RunSeen(
        run_id=run_id,
        workflow_id=workflow_id,
        workflow="Get Backups",
        trigger="manual",
        status=status,
        started=datetime(2026, 12, day, 12, 37, tzinfo=UTC),
        rank=1,
        error_category=None,
        steps=tuple(steps),
        edges=(),
        marker_nodes=frozenset({"store"}),
    )


def _other_run(n: int, *, workflow_id: int, day: int) -> runs.RunSeen:
    """A run that does not contain any inventory device."""
    return runs.RunSeen(
        run_id=1000 + n,
        workflow_id=workflow_id,
        workflow="Other",
        trigger="manual",
        status="success",
        started=datetime(2026, 12, day, 12, 0, tzinfo=UTC),
        rank=n + 1,
        error_category=None,
        steps=(),
        edges=(),
        marker_nodes=frozenset({"store"}),
    )


def _ask_backups(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, history: list[runs.RunSeen], **over: Any
) -> tuple[RunsHarness, str]:
    harness = RunsHarness(tmp_path, monkeypatch, **over)

    def load(scope: runs.RunScope, keys: Any) -> list[runs.RunSeen]:
        harness.scopes.append((scope, keys))
        return history

    harness.reader._load_history = load
    out = harness.call(
        "query_dataset", dataset="config_backups", select=["device_name", "last_checked"]
    )
    assert not out.is_error, out.content
    return harness, json.loads(out.content).get("note", "")


def test_a_failed_last_backup_run_is_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    history = [_backup_run(804, failed=True), _backup_run(700, failed=False, stored=True)]

    harness, note = _ask_backups(tmp_path, monkeypatch, history)

    assert "r1" in note and "run 804" in note and "Get Configs" in note
    assert "auth_failed" in note and "hunter2" not in note and "r2" not in note
    assert harness.scopes == [(runs.RunScope(backup_workflow=True), frozenset({"backup_checked"}))]
    assert "run:804" in harness.ctx.audit_refs


@pytest.mark.parametrize(
    "history",
    [
        [_backup_run(805, failed=False, stored=True), _backup_run(804, failed=True)],
        # the backup was stored, a later step failed
        [_backup_run(804, failed=True, stored=True)],
    ],
)
def test_a_backup_that_worked_is_not_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, history: list[runs.RunSeen]
) -> None:
    _, note = _ask_backups(tmp_path, monkeypatch, history)

    assert "failed" not in note


def test_runs_are_not_read_without_the_run_permission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness, note = _ask_backups(tmp_path, monkeypatch, [_backup_run(804, failed=True)], holds=ALL)

    assert harness.scopes == [] and "804" not in note


def test_a_run_history_that_cannot_be_read_does_not_stop_the_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = RunsHarness(tmp_path, monkeypatch)

    def broken(scope: runs.RunScope, keys: Any) -> list[runs.RunSeen]:
        raise RuntimeError("database gone")

    harness.reader._load_history = broken

    out = harness.call(
        "query_dataset", dataset="config_backups", select=["device_name", "last_checked"]
    )

    assert not out.is_error
    assert "could not be checked" in json.loads(out.content)["note"]


@pytest.mark.parametrize(
    ("holds", "sharing", "arguments"),
    [
        (HOLDS - {"device_data:read"}, None, {"select": ["device_name", "has_backup"]}),
        (HOLDS - {"device_data:read"}, None, {}),
        (HOLDS, SharingPolicy(inventory=True, content=False), {"select": ["device_name"]}),
        (HOLDS, SharingPolicy(inventory=True, content=False), {}),
        # nothing about the state of a backup is asked
        (HOLDS, None, {"select": ["device_name"]}),
    ],
)
def test_no_failure_note_without_the_rights_of_last_checked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    holds: frozenset[str],
    sharing: SharingPolicy | None,
    arguments: dict[str, Any],
) -> None:
    Repo.init(tmp_path)
    harness = RunsHarness(tmp_path, monkeypatch, holds=holds, sharing=sharing)

    out = harness.call("query_dataset", dataset="config_backups", **arguments)

    assert not out.is_error, out.content
    assert harness.scopes == [] and "FAILED" not in out.content


def test_the_note_covers_only_the_devices_of_the_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = RunsHarness(tmp_path, monkeypatch)
    harness.reader._load_history = lambda scope, keys: [_backup_run(804, failed=True)]

    out = harness.call(
        "query_dataset",
        dataset="config_backups",
        select=["device_name", "last_checked"],
        filters=[{"field": "device_name", "op": "ne", "value": "r1"}],
    )

    assert not out.is_error, out.content
    assert "FAILED" not in out.content and "run:804" not in harness.ctx.audit_refs


@pytest.mark.parametrize("status", ["running", "pending", "paused", "cancelled"])
def test_an_unfinished_run_is_not_the_last_backup_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    history = [
        _backup_run(900, failed=True, status=status),
        _backup_run(700, failed=False, stored=True, day=20),
    ]

    _, note = _ask_backups(tmp_path, monkeypatch, history)

    assert "900" not in note and "FAILED" not in note
    assert ("still open" in note) is (status != "cancelled")


def test_a_full_window_does_not_claim_the_last_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Workflow 2 was read back to day 20 only, so it may hold a newer backup of r1 than day 10.
    history = [_other_run(n, workflow_id=2, day=20) for n in range(runs.RUN_WINDOW - 1)]
    history.append(_backup_run(804, failed=True, day=10))

    _, note = _ask_backups(tmp_path, monkeypatch, history)

    assert "FAILED" not in note and "804" not in note
    assert f"{runs.RUN_WINDOW} newest" in note


def test_a_full_window_still_names_a_failure_newer_than_everything_unread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    history = [_backup_run(804, failed=True)]
    history += [_other_run(n, workflow_id=1, day=20) for n in range(runs.RUN_WINDOW - 1)]

    _, note = _ask_backups(tmp_path, monkeypatch, history)

    assert "run 804" in note


@pytest.mark.parametrize(
    ("history", "recorded"),
    [
        ([_backup_run(804, failed=True)], True),
        ([_backup_run(805, failed=False, stored=True)], False),
    ],
)
def test_a_stored_result_records_what_the_note_was_read_under(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    history: list[runs.RunSeen],
    recorded: bool,
) -> None:
    published: dict[str, Any] = {}

    async def publish(_ctx: object, _rows: object, **kwargs: Any) -> ToolOutput:
        published.update(kwargs)
        return ToolOutput("{}")

    monkeypatch.setattr(dataset_tools, "publish_table", publish)
    Repo.init(tmp_path)
    harness = RunsHarness(tmp_path, monkeypatch)
    harness.reader._load_history = lambda scope, keys: history

    harness.call("query_dataset", dataset="config_backups", select=["has_backup"])

    needed = {"workflow_runs:read", "device_data:read"}
    assert needed <= published["permissions"] if recorded else not needed & published["permissions"]


# -- a twin the glossary term leaves out still shares the name (records are kept by name) -------


def _load_one_of_twins(harness: RunsHarness, dataset: str, *fields: str) -> list[dict[str, Any]]:
    async def identities(_ctx: object, **_: Any) -> list[dict[str, Any]]:
        return [_row("r1"), _row("r1", "CityB") | {"id": "id-twin"}]

    harness.monkeypatch.setattr(dataset_common, "list_device_identities", identities)
    loaded = asyncio.run(harness.reader.load(dataset, fields, None, {"id-twin"}))
    assert loaded.device_ids == {}
    return loaded.rows


def test_a_marker_is_not_given_to_the_twin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    harness = RunsHarness(tmp_path, monkeypatch)

    rows = _load_one_of_twins(harness, "config_backups", "last_checked")

    assert [row["last_checked"] for row in rows] == [None]


def test_a_run_is_not_matched_to_the_twin_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = RunsHarness(tmp_path, monkeypatch)

    rows = _load_one_of_twins(harness, "runs", "participation")

    assert [row["participation"] for row in rows] != ["failed"]


def test_a_failed_run_is_not_reported_for_the_twin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = RunsHarness(tmp_path, monkeypatch)
    Repo.init(tmp_path)

    async def identities(_ctx: object, **_: Any) -> list[dict[str, Any]]:
        return [_row("r1"), _row("r1", "CityB") | {"id": "id-twin"}]

    monkeypatch.setattr(dataset_common, "list_device_identities", identities)
    harness.reader._load_history = lambda scope, keys: [_backup_run(804, failed=True)]

    loaded = asyncio.run(harness.reader.load("config_backups", ("has_backup",), None, {"id-twin"}))

    assert not any("FAILED" in note for note in loaded.notes)

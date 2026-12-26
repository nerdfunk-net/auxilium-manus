"""The dataset ``runs`` through ``query_dataset``: gates first, then reads (§66.19)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.dataset_loading import common as dataset_common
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

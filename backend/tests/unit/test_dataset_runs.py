"""The pure part of the dataset ``runs``: what one run says about one device (§66.19)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.models.base import Base
from core.models.runs import WorkflowRun, WorkflowStepResult
from core.models.workflows import Workflow
from models.reports import Filter
from repositories.run_repository import RunRepository
from services.datasets import run_history, runs
from services.datasets.config_backups import InventoryDevice
from services.datasets.query import DatasetError

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
SW1 = InventoryDevice("d1", "sw1", "CityA", "ios")
SW2 = InventoryDevice("d2", "sw2", "CityA", "ios")
FAILURE = {"phase": "connect", "kind": "timeout", "hint": "check_reachability"}


def _device(name: str, *errors: dict[str, Any], status: str = "success") -> dict[str, Any]:
    return {"name": name, "status": status, "errors": list(errors), "source": "nautobot"}


def _error(node: str, at: str = "2026-12-19T10:00:00") -> dict[str, Any]:
    return {
        "node_id": node,
        "code": "connect_failed",
        "message": "no answer",
        "occurred_at": at,
        "failure": FAILURE,
    }


def _step(node: str, status: str = "success", cause=None, **outcomes) -> runs.StepSeen:
    output = (
        {"outcomes": {name: {"devices": devices} for name, devices in outcomes.items()}}
        if outcomes
        else None
    )
    return runs.step_seen(
        node_id=node,
        step_type=f"type-{node}",
        name=f"Step {node}",
        status=status,
        failure=cause,
        error_message="boom" if status == "failed" else None,
        output=output,
    )


def _run(*steps: runs.StepSeen, status: str = "success", marker=("store",)) -> runs.RunSeen:
    ids = [s.node_id for s in steps]
    return runs.RunSeen(
        run_id=7,
        workflow_id=1,
        workflow="Get Backups",
        trigger="scheduled",
        status=status,
        started=datetime(2026, 12, 19, 8, 0, tzinfo=UTC),
        rank=1,
        error_category=None,
        steps=steps,
        edges=tuple((a, "success", b) for a, b in zip(ids, ids[1:], strict=False)),
        marker_nodes=frozenset(marker),
    )


def _rows(run: runs.RunSeen, *devices: InventoryDevice) -> dict[str, dict[str, Any]]:
    rows = runs.build_rows([run], devices or (SW1, SW2), now=NOW).rows
    return {row["device_name"]: row for row in rows}


def test_a_device_that_passed_the_marker_step_is_ok() -> None:
    both = {"d1": _device("sw1")}
    run = _run(_step("inv", success=both), _step("store", success=both))

    row = _rows(run)["sw1"]

    assert row["participation"] == "ok"
    assert row["stored_backup_marker"] is True
    assert row["backup_workflow"] is True
    assert (row["last_step"], row["started"], row["age_days"]) == ("Step store", "2026-12-19", 1)


def test_a_device_the_run_did_not_contain() -> None:
    both = {"d1": _device("sw1")}
    run = _run(_step("inv", success=both), _step("store", success=both))

    row = _rows(run)["sw2"]

    assert row["participation"] == "not_in_run"
    assert row["stored_backup_marker"] is False
    assert row["failed_step"] is None


def test_the_first_error_is_the_cause() -> None:
    seen = {"d1": _device("sw1")}
    failed = {"d1": _device("sw1", _error("cmd"), status="failed")}
    run = _run(
        _step("inv", success=seen),
        _step("cmd", "partial", failure=failed),
        _step("store", success={}),
    )

    row = _rows(run)["sw1"]

    assert row["participation"] == "failed"
    assert (row["failed_step"], row["failed_step_type"]) == ("Step cmd", "type-cmd")
    assert (row["failure_phase"], row["failure_kind"]) == ("connect", "timeout")
    assert row["failure_hint"] == "check_reachability"
    assert (row["failure_code"], row["failure_message"]) == ("connect_failed", "no answer")
    assert row["error_count"] == 1
    assert row["stored_backup_marker"] is False


def test_an_error_carried_into_later_outcomes_counts_once() -> None:
    failed = {"d1": _device("sw1", _error("cmd"), status="failed")}
    run = _run(_step("cmd", "partial", failure=failed), _step("mail", success=failed))

    assert _rows(run)["sw1"]["error_count"] == 1


def test_a_step_that_failed_as_a_whole_is_the_cause_for_what_entered_it() -> None:
    seen = {"d1": _device("sw1")}
    run = _run(
        _step("inv", success=seen),
        _step("push", "failed", cause={"phase": "git", "kind": "push_rejected"}),
        status="failed",
    )

    row = _rows(run)["sw1"]

    assert row["participation"] == "failed"
    assert (row["failed_step"], row["failure_kind"]) == ("Step push", "push_rejected")
    assert row["failure_message"] == "boom"


@pytest.mark.parametrize("status", ["pending", "running", "paused", "cancelled"])
def test_an_unfinished_run_says_unknown(status: str) -> None:
    seen = {"d1": _device("sw1")}
    run = _run(_step("inv", success=seen), _step("store", "pending"), status=status)

    rows = _rows(run)

    assert rows["sw1"]["participation"] == "unknown"
    assert rows["sw2"]["participation"] == "unknown"
    assert rows["sw2"]["stored_backup_marker"] is None


def test_a_run_whose_selection_failed_cannot_say_who_was_not_in_it() -> None:
    run = _run(_step("inv", "failed"), _step("store", "skipped"), status="failed")

    assert _rows(run)["sw1"]["participation"] == "unknown"


def test_a_selection_of_no_device_is_readable() -> None:
    run = _run(_step("inv", success={}))

    assert _rows(run)["sw1"]["participation"] == "not_in_run"


def test_a_workflow_without_a_marker_step_leaves_the_marker_empty() -> None:
    run = _run(_step("inv", success={"d1": _device("sw1")}), marker=())

    row = _rows(run)["sw1"]

    assert row["backup_workflow"] is False
    assert row["stored_backup_marker"] is None


def test_a_device_of_another_source_is_matched_by_a_unique_name() -> None:
    run = _run(_step("inv", success={"cc-9": _device("sw1")}))

    matched, outside = runs.match_devices(run, (SW1, SW2))

    assert matched == {"d1": "cc-9"}
    assert outside == 0


def test_devices_outside_the_inventory_are_counted_not_listed() -> None:
    run = _run(_step("inv", success={"x": _device("elsewhere")}))

    assert runs.match_devices(run, (SW1,)) == ({}, 1)


def _filter(field: str, op: str, value: Any) -> Filter:
    return Filter(field=field, op=op, value=value)


def test_the_scope_takes_the_run_filters() -> None:
    scope = runs.run_scope(
        [
            _filter("workflow", "in", ["A", "B"]),
            _filter("run_id", "eq", 7),
            _filter("backup_workflow", "eq", True),
            _filter("device_name", "eq", "sw1"),
        ]
    )

    assert scope == runs.RunScope(frozenset({"A", "B"}), frozenset({7}), True)


def test_two_filters_on_one_field_both_apply() -> None:
    scope = runs.run_scope([_filter("workflow", "eq", "A"), _filter("workflow", "eq", "B")])

    assert scope.workflows == frozenset()


def test_other_operators_do_not_narrow_the_scope() -> None:
    assert runs.run_scope([_filter("workflow", "contains", "Back")]) == runs.RunScope()


def test_too_many_rows_is_an_error() -> None:
    run = _run(_step("inv", success={}))
    many = [InventoryDevice(f"i{n}", f"n{n}", "", None) for n in range(runs.MAX_ROWS + 1)]

    with pytest.raises(DatasetError):
        runs.build_rows([run], many, now=NOW)


# -- the stored runs ---------------------------------------------------------------------------


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with sessionmaker(engine)() as session:
        yield session


def _workflow(db, name: str, creator: int, visibility: str, key: str | None = "backup_checked"):
    nodes = [{"id": "inv", "data": {"kind": "get-nautobot-devices", "pluginConfig": {}}}]
    if key:
        nodes.append(
            {"id": "store", "data": {"kind": "store-in-db", "pluginConfig": {"storage_key": key}}}
        )
    row = Workflow(
        name=name,
        creator_id=creator,
        visibility=visibility,
        canvas_nodes=nodes,
        canvas_edges=[{"source": "inv", "target": "store"}] if key else [],
    )
    db.add(row)
    db.flush()
    return row


def _stored_run(db, workflow: Workflow, day: int) -> WorkflowRun:
    run = WorkflowRun(
        uuid=f"u-{workflow.id}-{day}",
        workflow_id=workflow.id,
        status="success",
        trigger_type="manual",
        created_at=datetime(2026, 12, day, tzinfo=UTC),
    )
    db.add(run)
    db.flush()
    db.add(
        WorkflowStepResult(
            run_id=run.id,
            step_node_id="inv",
            step_type="get-nautobot-devices",
            step_name="Devices",
            status="success",
            output={"outcomes": {"success": {"devices": {"d1": {"name": "sw1"}}}}},
        )
    )
    db.commit()
    return run


def _history(db, scope=runs.RunScope(), keys=frozenset({"backup_checked"})):
    return run_history.run_history(db, 1, scope, keys)


def test_only_visible_workflows_are_read(db) -> None:
    for name, creator, visibility in (
        ("mine", 1, "private"),
        ("public", 2, "public"),
        ("theirs", 2, "private"),
    ):
        _stored_run(db, _workflow(db, name, creator, visibility), 1)

    assert {r.workflow for r in _history(db)} == {"mine", "public"}
    assert _history(db, runs.RunScope(workflows=frozenset({"theirs"}))) == []


def test_runs_are_ranked_per_workflow_even_when_one_is_asked_for(db) -> None:
    workflow = _workflow(db, "Get Backups", 1, "public")
    older, _newer = _stored_run(db, workflow, 1), _stored_run(db, workflow, 2)

    found = _history(db, runs.RunScope(run_ids=frozenset({older.id})))

    assert [(r.run_id, r.rank) for r in found] == [(older.id, 2)]
    assert found[0].steps[0].outcomes is not None
    assert found[0].marker_nodes == {"store"}


def test_the_backup_filter_reads_only_backup_workflows(db) -> None:
    backup = _workflow(db, "Get Backups", 1, "public")
    other = _workflow(db, "Other", 1, "public", key=None)
    wanted = _stored_run(db, backup, 1)
    for day in range(2, 2 + runs.RUN_WINDOW):
        _stored_run(db, other, day)

    found = _history(db, runs.RunScope(backup_workflow=True))
    assert [r.run_id for r in found] == [wanted.id]


# -- review fixes: the cap, the window, matching and broken input ------------------------------


def _many(count: int) -> list[InventoryDevice]:
    return [InventoryDevice(f"i{n}", f"n{n}", "", None) for n in range(count)]


def test_the_row_cap_counts_only_matching_rows() -> None:
    run = _run(_step("inv", success={"i3": _device("n3", _error("inv"), status="failed")}))

    built = runs.build_rows(
        [run] * 2,
        _many(runs.MAX_ROWS),
        now=NOW,
        keep=lambda row: row["participation"] == "failed",
    )

    assert [r["device_name"] for r in built.rows] == ["n3", "n3"]


def test_an_equal_id_of_another_source_is_not_the_same_device() -> None:
    seen = {"d1": {"name": "sw2", "source": "catalyst_center"}}
    run = _run(_step("inv", success=seen))

    assert runs.match_devices(run, (SW1, SW2)) == ({"d2": "d1"}, 0)


def test_a_run_without_the_marker_step_says_nothing_about_the_marker() -> None:
    run = _run(_step("inv", success={"d1": _device("sw1")}))  # "store" added later

    rows = _rows(run)

    assert rows["sw1"]["stored_backup_marker"] is None
    assert rows["sw2"]["stored_backup_marker"] is None


def test_a_fractional_run_number_selects_nothing() -> None:
    assert runs.run_scope([_filter("run_id", "eq", 41.5)]).run_ids == frozenset()


def test_rank_day_and_status_narrow_the_window() -> None:
    scope = runs.run_scope(
        [
            _filter("recency_rank", "lte", 2),
            _filter("run_status", "eq", "failed"),
            _filter("started", "gte", "2026-12-01"),
            _filter("started", "lt", "2026-12-10"),
        ]
    )

    assert (scope.max_rank, scope.statuses) == (2, frozenset({"failed"}))
    assert (scope.started_from, scope.started_to) == (date(2026, 12, 1), date(2026, 12, 10))


def test_a_busy_workflow_cannot_push_another_out_of_the_window(db) -> None:
    quiet = _stored_run(db, _workflow(db, "Get Backups", 1, "public"), 1)
    busy = _workflow(db, "Busy", 1, "public", key=None)
    for day in range(2, 3 + runs.RUN_WINDOW):
        _stored_run(db, busy, day)

    found = _history(db)

    assert len(found) == runs.RUN_WINDOW
    assert quiet.id in {r.run_id for r in found}
    assert [r.started for r in found] == sorted((r.started for r in found), reverse=True)


def test_rank_and_day_filters_reach_the_database(db) -> None:
    workflow = _workflow(db, "Get Backups", 1, "public")
    made = [_stored_run(db, workflow, day).id for day in (1, 2, 3)]

    newest = _history(db, runs.RunScope(max_rank=1))
    early = _history(db, runs.RunScope(started_to=date(2026, 12, 1)))

    assert [r.run_id for r in newest] == [made[2]]
    assert [(r.run_id, r.rank) for r in early] == [(made[0], 3)]


def test_the_repository_applies_visibility_itself(db) -> None:
    hidden = _workflow(db, "theirs", 2, "private")
    _stored_run(db, hidden, 1)

    repository = RunRepository(db)

    assert repository.list_ranked_runs(1, {hidden.id}, limit=5) == []
    assert repository.list_ranked_runs(2, {hidden.id}, run_ids=set(), limit=5) == []


def test_a_broken_canvas_does_not_fail_the_query(db) -> None:
    broken = _workflow(db, "Broken", 1, "public")
    broken.canvas_nodes = ["nonsense", {"no": "id"}, {"id": "x", "data": "text"}]
    broken.canvas_edges = [None, 7]
    db.commit()
    _stored_run(db, broken, 1)

    assert [r.workflow for r in _history(db)] == ["Broken"]

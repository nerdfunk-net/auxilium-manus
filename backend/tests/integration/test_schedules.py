"""Schedules through the real app and the Hatchet engine (doc/SCHEDULES.md).

A schedule registers a cron entry with the engine, runs its workflow as its creator and, once
fired, hands the run to the *background tier*, a second worker that registers the published
workflows at its start. The tests start that worker themselves (``running_worker`` with
``hatchet.dynamic_worker``) after the schedule exists.

The workflow needs no lab device: one fake list entry and a marker step. Every schedule is
deleted in ``finally`` (and its cron entry removed from the engine if the delete did not).
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest

import core.database as db_mod
from core.models.runs import WorkflowRun
from core.models.users import User
from tests.integration.helpers.api import API, bearer, lab_user, token_of, wait_for_run
from tests.integration.helpers.hatchet_worker import running_worker
from tests.integration.helpers.workflows import edge, node

pytestmark = [
    pytest.mark.integration,
    pytest.mark.hatchet,
    pytest.mark.usefixtures("require_postgres", "clean_tables"),
]

FAR_FUTURE_CRON = "0 3 1 1 *"  # 03:00 on 1 January: never fires during a test
FIRE_AFTER_SECONDS = 20


def _workflow_body() -> dict:
    nodes = [
        node(
            "list",
            "get-from-list",
            {
                "devices": [
                    {"name": "itest-x", "ip_address": "192.0.2.9", "network_driver": "cisco_ios"}
                ]
            },
        ),
        node(
            "mark",
            "update-attribute",
            {
                "attributes": [
                    {"mode": "fixed", "destination_path": "device.hostname", "fixed_value": "seen"}
                ]
            },
        ),
    ]
    return {
        "name": "itest-schedule",
        "visibility": "public",
        "canvas_nodes": nodes,
        "canvas_edges": [edge("list", "mark")],
    }


def _cron_names(workflow_id: int) -> list[str]:
    from hatchet.client import hatchet

    rows = hatchet.cron.list().rows or []
    return [c.name for c in rows if f"workflow-{workflow_id}-schedule-" in (c.name or "")]


@contextmanager
def _schedules(client, headers, workflow_id: int) -> Iterator[list[dict]]:
    """Collect the schedules a test creates; delete them (and any left cron entry) afterwards."""
    created: list[dict] = []
    try:
        yield created
    finally:
        for schedule in created:
            client.delete(f"{API}/schedules/{schedule['id']}", headers=headers)
        from hatchet.client import hatchet

        for cron in hatchet.cron.list().rows or []:
            if f"workflow-{workflow_id}-schedule-" in (cron.name or ""):
                hatchet.cron.delete(cron.metadata.id)


def _create(client, headers, created: list[dict], workflow_id: int, **body) -> dict:
    response = client.post(
        f"{API}/schedules", headers=headers, json={"workflow_id": workflow_id, **body}
    )
    assert response.status_code == 201, response.text
    created.append(response.json())
    return response.json()


@pytest.fixture
def setup(api_client, hatchet_worker):
    with lab_user("admin") as admin:
        headers = bearer(token_of(api_client, admin))
        workflow = api_client.post(f"{API}/workflows", headers=headers, json=_workflow_body())
        assert workflow.status_code == 201
        workflow_id = workflow.json()["id"]
        with _schedules(api_client, headers, workflow_id) as created:
            yield api_client, headers, workflow_id, created, admin


def test_a_cron_schedule_is_stored_registered_edited_and_removed(setup) -> None:
    client, headers, workflow_id, created, _admin = setup

    schedule = _create(
        client,
        headers,
        created,
        workflow_id,
        name="itest",
        schedule_type="cron",
        cron_expression=FAR_FUTURE_CRON,
    )

    assert (schedule["enabled"], schedule["cron_expression"], schedule["last_triggered_at"]) == (
        True,
        FAR_FUTURE_CRON,
        None,
    )
    assert _cron_names(workflow_id) == [f"workflow-{workflow_id}-schedule-{schedule['id']}"]
    listed = client.get(f"{API}/schedules", headers=headers).json()
    assert schedule["id"] in [s["id"] for s in listed]

    disabled = client.put(
        f"{API}/schedules/{schedule['id']}", headers=headers, json={"enabled": False}
    )
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False

    assert client.delete(f"{API}/schedules/{schedule['id']}", headers=headers).status_code == 204
    assert client.get(f"{API}/schedules/{schedule['id']}", headers=headers).status_code == 404
    assert _cron_names(workflow_id) == [], "the engine entry is removed with the schedule"


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (
            {"schedule_type": "cron", "cron_expression": "not a cron"},
            "Invalid schedule configuration",
        ),
        ({"schedule_type": "cron"}, "cron_expression is required"),
        (
            {"schedule_type": "once", "run_at": "2020-01-01T00:00:00Z"},
            "run_at must be in the future",
        ),
    ],
    ids=["bad-cron", "no-cron", "past-run-at"],
)
def test_an_invalid_schedule_is_refused_and_registers_nothing(setup, body, message) -> None:
    client, headers, workflow_id, _created, _admin = setup

    response = client.post(
        f"{API}/schedules", headers=headers, json={"workflow_id": workflow_id, **body}
    )

    assert response.status_code == 400
    assert message in response.json()["detail"]
    assert _cron_names(workflow_id) == []
    assert client.get(f"{API}/schedules", headers=headers).json() == []


def test_a_viewer_cannot_use_schedules(setup) -> None:
    client, headers, workflow_id, created, _admin = setup
    schedule = _create(
        client, headers, created, workflow_id, schedule_type="cron", cron_expression=FAR_FUTURE_CRON
    )
    with lab_user("viewer") as viewer:
        viewer_headers = bearer(token_of(client, viewer))

        assert client.get(f"{API}/schedules", headers=viewer_headers).status_code == 403
        assert (
            client.post(
                f"{API}/schedules",
                headers=viewer_headers,
                json={
                    "workflow_id": workflow_id,
                    "schedule_type": "cron",
                    "cron_expression": "0 3 1 1 *",
                },
            ).status_code
            == 403
        )
        assert (
            client.post(f"{API}/schedules/{schedule['id']}/run", headers=viewer_headers).status_code
            == 403
        )
        assert (
            client.delete(f"{API}/schedules/{schedule['id']}", headers=viewer_headers).status_code
            == 403
        )


def test_run_now_starts_a_scheduled_run_and_leaves_the_schedule_alone(setup, tmp_path) -> None:
    client, headers, workflow_id, created, _admin = setup
    schedule = _create(
        client, headers, created, workflow_id, schedule_type="cron", cron_expression=FAR_FUTURE_CRON
    )

    with running_worker(tmp_path / "background", "hatchet.dynamic_worker"):
        response = client.post(f"{API}/schedules/{schedule['id']}/run", headers=headers)
        assert response.status_code == 202
        run = wait_for_run(client, response.json()["run_id"], headers, timeout=90)

    assert run["status"] == "success"
    assert run["trigger_type"] == "scheduled"
    with db_mod.SessionLocal() as db:
        assert db.get(WorkflowRun, run["id"]).schedule_id == schedule["id"]
    after = client.get(f"{API}/schedules/{schedule['id']}", headers=headers).json()
    assert (after["enabled"], after["last_triggered_at"]) == (True, None)


def _wait_for_runs(client, headers, workflow_id: int, count: int, timeout: float) -> list[dict]:
    deadline = time.monotonic() + timeout
    while True:
        runs = client.get(f"{API}/workflows/{workflow_id}/runs", headers=headers).json()["runs"]
        if len(runs) >= count and all(r["status"] in {"success", "failed"} for r in runs):
            return runs
        if time.monotonic() > deadline:
            return runs
        time.sleep(2)


def test_a_one_time_schedule_fires_at_its_time_and_is_consumed(setup, tmp_path) -> None:
    client, headers, workflow_id, created, _admin = setup
    run_at = datetime.now(UTC) + timedelta(seconds=FIRE_AFTER_SECONDS)
    schedule = _create(
        client,
        headers,
        created,
        workflow_id,
        name="once",
        schedule_type="once",
        run_at=run_at.isoformat(),
    )

    with running_worker(tmp_path / "background", "hatchet.dynamic_worker"):
        runs = _wait_for_runs(client, headers, workflow_id, 1, timeout=FIRE_AFTER_SECONDS + 60)

    assert len(runs) == 1
    assert (runs[0]["status"], runs[0]["trigger_type"]) == ("success", "scheduled")
    with db_mod.SessionLocal() as db:
        assert db.get(WorkflowRun, runs[0]["id"]).schedule_id == schedule["id"]
    after = client.get(f"{API}/schedules/{schedule['id']}", headers=headers).json()
    assert after["enabled"] is False, "a one-time schedule is consumed by its fire"
    assert after["last_triggered_at"] is not None


def test_a_schedule_of_a_user_who_became_inactive_is_disabled_instead_of_run(setup) -> None:
    """At every fire the creator is re-checked. The user is deactivated straight in the database,
    so that no service disables the schedule first: only the fire-time check can stop it."""
    client, admin_headers, workflow_id, created, _admin = setup
    with lab_user("admin") as creator:
        creator_headers = bearer(token_of(client, creator))
        run_at = datetime.now(UTC) + timedelta(seconds=FIRE_AFTER_SECONDS)
        schedule = _create(
            client,
            creator_headers,
            created,
            workflow_id,
            name="orphan",
            schedule_type="once",
            run_at=run_at.isoformat(),
        )
        with db_mod.SessionLocal() as db:
            db.get(User, creator.id).is_active = False
            db.commit()

        deadline = time.monotonic() + FIRE_AFTER_SECONDS + 60
        while time.monotonic() < deadline:
            after = client.get(f"{API}/schedules/{schedule['id']}", headers=admin_headers).json()
            if after["enabled"] is False:
                break
            time.sleep(2)

        assert after["enabled"] is False, "the fire disabled the schedule"
        runs = client.get(f"{API}/workflows/{workflow_id}/runs", headers=admin_headers).json()[
            "runs"
        ]
        assert runs == [], "and started no run"


def test_deactivating_or_deleting_the_creator_disables_or_removes_their_schedules(setup) -> None:
    client, admin_headers, workflow_id, created, _admin = setup
    with lab_user("admin") as creator:
        creator_headers = bearer(token_of(client, creator))
        schedule = _create(
            client,
            creator_headers,
            created,
            workflow_id,
            schedule_type="cron",
            cron_expression=FAR_FUTURE_CRON,
        )

        deactivated = client.put(
            f"{API}/users/{creator.id}", headers=admin_headers, json={"is_active": False}
        )
        assert deactivated.status_code == 200, deactivated.text
        after = client.get(f"{API}/schedules/{schedule['id']}", headers=admin_headers).json()
        assert after["enabled"] is False

        assert client.delete(f"{API}/users/{creator.id}", headers=admin_headers).status_code == 204
        assert (
            client.get(f"{API}/schedules/{schedule['id']}", headers=admin_headers).status_code
            == 404
        )

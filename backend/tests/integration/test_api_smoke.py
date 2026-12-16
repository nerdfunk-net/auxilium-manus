"""The whole app over HTTP: create a workflow, validate it, run it on the lab, read the result.

This is the "is the app running?" test: the real FastAPI app (in-process, test database),
dispatching through Hatchet to the test worker, against the three lab devices and one dead one.
"""

from __future__ import annotations

import time

import pytest

from tests.integration.helpers import faults
from tests.integration.helpers.api import API, bearer, lab_user, token_of
from tests.integration.helpers.workflows import edge, node

pytestmark = [
    pytest.mark.integration,
    pytest.mark.hatchet,
    pytest.mark.usefixtures("require_postgres", "require_cisco_device", "clean_tables"),
]

TERMINAL = {"success", "failed", "cancelled"}


def _nodes(ssh_credential, devices):
    fan = {
        "fan_out": {"enabled": True, "mode": "per_device", "chunk_size": 1, "max_concurrency": 10}
    }
    return [
        node("list", "get-from-list", faults.list_config(*devices, **fan)),
        node(
            "cmd",
            "run-command",
            {"credential_reference": ssh_credential, "commands": ["show clock"], "parser": "none"},
        ),
        node("join", "fan-in", {}),
    ], [edge("list", "cmd"), edge("cmd", "join")]


def _wait_for(client, run_id: int, headers: dict[str, str], timeout: float = 180) -> dict:
    deadline = time.monotonic() + timeout
    while True:
        run = client.get(f"{API}/runs/{run_id}", headers=headers).json()
        if run["status"] in TERMINAL:
            return run
        if time.monotonic() > deadline:
            raise TimeoutError(f"run {run_id} still {run['status']!r} after {timeout:.0f}s")
        time.sleep(1)


def test_workflow_lifecycle_over_http(api_client, hatchet_worker, ssh_credential) -> None:
    healthy = faults.healthy_devices(3)
    bad = faults.unreachable_device()
    nodes, edges = _nodes(ssh_credential, (*healthy, bad))

    with lab_user("admin") as admin, lab_user("viewer") as viewer:
        h_admin = bearer(token_of(api_client, admin))
        h_viewer = bearer(token_of(api_client, viewer))

        assert api_client.get("/health").json() == {"status": "ok"}

        created = api_client.post(
            f"{API}/workflows",
            headers=h_admin,
            json={
                "name": "itest-smoke",
                "visibility": "public",
                "canvas_nodes": nodes,
                "canvas_edges": edges,
            },
        )
        assert created.status_code == 201
        wf_id = created.json()["id"]

        validation = api_client.post(f"{API}/workflows/{wf_id}/validate", headers=h_admin).json()
        assert validation == {"findings": [], "has_errors": False}

        refused = api_client.post(f"{API}/workflows/{wf_id}/runs", headers=h_viewer, json={})
        assert refused.status_code == 403, "a viewer may read workflows but not run them"

        started = api_client.post(f"{API}/workflows/{wf_id}/runs", headers=h_admin, json={})
        assert started.status_code == 201
        run_id = started.json()["id"]

        run = _wait_for(api_client, run_id, h_admin)

        assert run["status"] == "success"
        assert {s["step_node_id"]: s["status"] for s in run["step_results"]} == {
            "list": "success",
            "cmd": "partial",
            "join": "success",
        }
        assert {tuple(g["device_names"]): g["status"] for g in run["device_groups"]} == {
            **{(d.name,): "success" for d in healthy},
            (bad.name,): "failed",
        }

        events = api_client.get(f"{API}/runs/{run_id}/events", headers=h_admin).json()["events"]
        by_host = {}
        for event in events:
            by_host.setdefault(event["device_name"], set()).add(event["kind"])
        assert "connect_failed" in by_host[faults.UNREACHABLE_HOST]
        assert all("connected" in by_host[d.ip_address] for d in healthy)

        # The run of a public workflow is readable by a viewer, and listed.
        assert api_client.get(f"{API}/runs/{run_id}", headers=h_viewer).status_code == 200
        listed = api_client.get(f"{API}/workflows/{wf_id}/runs", headers=h_viewer).json()["runs"]
        assert [r["id"] for r in listed] == [run_id]

        # Only the person who started a run may delete it; a viewer may not.
        assert api_client.delete(f"{API}/runs/{run_id}", headers=h_viewer).status_code in {403, 404}
        assert api_client.delete(f"{API}/runs/{run_id}", headers=h_admin).status_code == 204
        assert api_client.get(f"{API}/runs/{run_id}", headers=h_admin).status_code == 404
        assert api_client.delete(f"{API}/workflows/{wf_id}", headers=h_admin).status_code == 204
        assert api_client.get(f"{API}/workflows/{wf_id}", headers=h_admin).status_code == 404

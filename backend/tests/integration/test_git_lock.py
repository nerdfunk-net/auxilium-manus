"""Concurrent runs that push to the same repository (the per-repository lock, plan R7).

Four workflows start together; each writes one file to its own subdirectory and pushes. Without
the lock they would race on the shared working tree (``index.lock``, rejected non-fast-forward
pushes, half-made commits). With it all four succeed and the history is one straight line with
every file in it. The lock lives in Redis (``MANUS_REDIS_HOST``), which the worker and the tests
share.
"""

from __future__ import annotations

import pytest

import core.database as db_mod
from tests.integration.helpers import faults, gallery
from tests.integration.helpers.api import API, bearer, lab_user, token_of, wait_for_run
from tests.integration.helpers.git_scratch import fresh_clone, scratch_repository
from tests.integration.helpers.workflows import edge, node

pytestmark = [
    pytest.mark.integration,
    pytest.mark.hatchet,
    pytest.mark.mutations,
    pytest.mark.usefixtures("require_postgres", "require_gitea", "clean_tables"),
]

RUNS = 4
TEMPLATE = {
    "id": 1,
    "name": "itest-lock",
    "template_type": "jinja2",
    "category": "netmiko",
    "content": "snmp-server contact itest-lock\n",
}


def _workflow(index: int, template_id: int, repo_id: int) -> dict:
    device = faults.ListDevice(f"itest-lock-{index}", f"192.0.2.{20 + index}")
    nodes = [
        node("list", "get-from-list", faults.list_config(device)),
        node("render", "render-jinja-template", {"template_id": template_id}),
        node(
            "store",
            "store-artifact",
            {
                "destination": "git",
                "git_repository_id": repo_id,
                "repository_subdirectory": f"run{index}",
                "content_source": "rendered_template",
                "source_step_node_id": "render",
                "filename_template": "{device.name}.cfg",
            },
        ),
        node(
            "push",
            "git-push",
            {"git_repository_id": repo_id, "commit_message_template": f"itest run{index}"},
        ),
    ]
    return {
        "name": f"itest-lock-{index}",
        "visibility": "public",
        "canvas_nodes": nodes,
        "canvas_edges": [edge("list", "render"), edge("render", "store"), edge("store", "push")],
    }


def test_runs_that_push_at_the_same_time_all_succeed_in_one_straight_history(
    api_client, hatchet_worker, git_repository, tmp_path
) -> None:
    with db_mod.SessionLocal() as db, scratch_repository(db, git_repository) as scratch:
        with lab_user("admin") as admin:
            headers = bearer(token_of(api_client, admin))
            template_id = gallery.create_templates(db, [TEMPLATE], admin.id)[1]
            run_ids = []
            for index in range(RUNS):
                body = _workflow(index, template_id, scratch["id"])
                created = api_client.post(f"{API}/workflows", headers=headers, json=body)
                assert created.status_code == 201, created.text
                workflow_id = created.json()["id"]
                started = api_client.post(
                    f"{API}/workflows/{workflow_id}/runs", headers=headers, json={}
                )
                assert started.status_code == 201, started.text
                run_ids.append(started.json()["id"])

            runs = [wait_for_run(api_client, run_id, headers, timeout=240) for run_id in run_ids]

        statuses = [
            (r["status"], {s["step_node_id"]: s["status"] for s in r["step_results"]}) for r in runs
        ]
        assert all(status == "success" for status, _steps in statuses), statuses

        remote, path = fresh_clone(scratch["repository"], tmp_path / "verify")
        base = git_repository["repository"]["branch"]
        commits = list(remote.iter_commits(f"origin/{base}..origin/{scratch['branch']}"))
        assert sorted(c.message.strip() for c in commits) == [f"itest run{i}" for i in range(RUNS)]
        assert all(len(c.parents) == 1 for c in commits), "a straight line, no merge commits"
        for index in range(RUNS):
            assert (path / f"run{index}" / f"itest-lock-{index}.cfg").is_file()

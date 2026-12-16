"""Staged change requests through the real app: stage, review, approve, deploy.

See ``doc/CICD_PIPELINE.md``.

The stage run renders one file per lab device, pushes it to the branch ``manus/cr-<run id>`` of a
scratch repository and records a change request. A reviewer approves it over the API, which starts
the deploy workflow as the approver. The deploy workflow here only reads the reviewed files back
(``from-change-request``) and posts to Mattermost, so no device is configured: what is tested is
the pipeline, not a config push.

The remote branches the app creates (``manus/cr-*``) are deleted in ``finally``.
"""

from __future__ import annotations

import pytest

from tests.integration.helpers import faults
from tests.integration.helpers.api import API, bearer, lab_user, token_of, wait_for_run
from tests.integration.helpers.change_requests import push_extra_commit, staged_change_request
from tests.integration.helpers.git_scratch import fresh_clone
from tests.integration.helpers.mattermost import now_ms

pytestmark = [
    pytest.mark.integration,
    pytest.mark.hatchet,
    pytest.mark.mutations,
    pytest.mark.usefixtures(
        "require_postgres",
        "require_cisco_device",
        "require_gitea",
        "require_mattermost",
        "clean_tables",
    ),
]


@pytest.fixture
def staged(api_client, session_db, git_repository, mattermost_source, mattermost_session):
    mattermost = (mattermost_source, mattermost_session.team, mattermost_session.channel)
    with staged_change_request(
        api_client, session_db, git_repository, mattermost, faults.healthy_devices(3)
    ) as change_request:
        yield change_request


def _get(client, staged, suffix=""):
    return client.get(f"{API}/change-requests/{staged.id}{suffix}", headers=staged.headers)


def _post(client, staged, action, **kwargs):
    return client.post(
        f"{API}/change-requests/{staged.id}/{action}", headers=staged.headers, **kwargs
    )


def test_staging_pushes_the_reviewed_files_to_their_own_branch(
    api_client, staged, tmp_path
) -> None:
    cr = _get(api_client, staged).json()

    assert cr["status"] == "staged"
    assert cr["branch"].startswith("manus/cr-")
    assert cr["base_branch"] == staged.scratch["branch"]
    assert cr["diff_stats"] == {"additions": 3, "deletions": 0, "files": 3, "truncated": False}
    assert sorted(d["name"] for d in cr["devices"]) == sorted(d.name for d in staged.devices)

    remote, path = fresh_clone(staged.repository(cr["branch"]), tmp_path)
    assert sorted(p.name for p in path.glob("*.cfg")) == [f"{d.name}.cfg" for d in staged.devices]
    assert remote.head.commit.hexsha == cr["commit_sha"], "the reviewed commit is the branch tip"
    base_commits = list(remote.iter_commits(f"origin/{cr['base_branch']}..origin/{cr['branch']}"))
    assert len(base_commits) == 1, "one commit on top of the base branch; the base is untouched"

    diff = _get(api_client, staged, "/diff")
    assert diff.status_code == 200
    for device in staged.devices:
        assert f"snmp-server contact itest-change-{device.name}" in diff.text


def test_approve_deploys_the_change_as_the_approver(
    api_client, staged, mattermost_session
) -> None:
    started_ms = now_ms()

    approved = _post(api_client, staged, "approve")

    assert approved.status_code == 200
    assert approved.json()["status"] == "deploying"
    deploy_run = wait_for_run(api_client, approved.json()["deploy_run_id"], staged.headers)
    assert deploy_run["status"] == "success"
    assert {s["step_node_id"]: s["status"] for s in deploy_run["step_results"]} == {
        "from_cr": "success",
        "notify": "success",
    }
    final = _get(api_client, staged).json()
    assert (final["status"], final["approved_via"]) == ("deployed", "ui")
    assert final["approved_by_username"], "the approver is recorded"
    assert f"{staged.marker} deployed 3 device(s)" in mattermost_session.posts_since(started_ms)


def test_a_second_approval_is_refused_and_starts_no_second_deploy(api_client, staged) -> None:
    first = _post(api_client, staged, "approve")
    wait_for_run(api_client, first.json()["deploy_run_id"], staged.headers)

    second = _post(api_client, staged, "approve")

    assert second.status_code == 409
    runs = api_client.get(
        f"{API}/workflows/{staged.deploy_workflow_id}/runs", headers=staged.headers
    ).json()["runs"]
    assert len(runs) == 1, "exactly one deploy run"


def test_a_rejected_change_cannot_be_approved(api_client, staged) -> None:
    rejected = _post(api_client, staged, "reject", json={"reason": "not tonight"})

    assert rejected.status_code == 200
    assert (rejected.json()["status"], rejected.json()["reject_reason"]) == (
        "rejected",
        "not tonight",
    )
    assert rejected.json()["deploy_run_id"] is None
    assert _post(api_client, staged, "approve").status_code == 409


def test_a_viewer_can_read_a_change_request_but_not_decide_on_it(api_client, staged) -> None:
    with lab_user("viewer") as viewer:
        headers = bearer(token_of(api_client, viewer))
        url = f"{API}/change-requests/{staged.id}"

        assert api_client.get(url, headers=headers).status_code == 200
        assert api_client.get(f"{url}/diff", headers=headers).status_code == 200
        assert api_client.post(f"{url}/approve", headers=headers).status_code == 403
        assert api_client.post(f"{url}/reject", headers=headers).status_code == 403

    assert _get(api_client, staged).json()["status"] == "staged"


def test_a_branch_that_moved_after_the_review_is_not_deployed(
    api_client, staged, mattermost_session, tmp_path
) -> None:
    """The deploy is pinned to the reviewed commit: a late push stops it, nothing is deployed."""
    started_ms = now_ms()
    push_extra_commit(staged.repository(staged.branch), tmp_path / "late", "late-edit.cfg")

    approved = _post(api_client, staged, "approve")
    deploy_run = wait_for_run(api_client, approved.json()["deploy_run_id"], staged.headers)

    assert deploy_run["status"] == "failed"
    steps = {s["step_node_id"]: s["status"] for s in deploy_run["step_results"]}
    assert steps["notify"] != "success"
    final = _get(api_client, staged).json()
    assert final["status"] == "failed"
    assert final["deploy_error"], "the reason is recorded on the change request"
    assert not [m for m in mattermost_session.posts_since(started_ms) if staged.marker in m]

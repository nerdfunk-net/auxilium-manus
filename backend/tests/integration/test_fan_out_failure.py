"""Fan-out through Hatchet: only the failed devices leave through ``failure`` (plan F1, F3, F6, F9).

Same contract as ``test_failure_routing.py``, but run the way the app runs it: the run is
dispatched to the Hatchet engine, children execute on the test worker (``hatchet_worker``),
and the parent merges their results at Fan In.

Needs three healthy lab devices (``LAB_DEVICE_HOSTS``) and the Hatchet engine of backend/.env.
"""

from __future__ import annotations

import uuid

import pytest

import core.database as db_mod
from tests.integration.helpers import faults
from tests.integration.helpers.git_scratch import fresh_clone, scratch_repository
from tests.integration.helpers.hatchet_runs import FinishedRun, run_and_wait
from tests.integration.helpers.mattermost import now_ms
from tests.integration.helpers.workflows import build_linear_workflow, edge, node

pytestmark = [
    pytest.mark.integration,
    pytest.mark.hatchet,
    pytest.mark.usefixtures("require_postgres", "require_cisco_device", "clean_tables"),
]


@pytest.fixture
def session(hatchet_worker):
    s = db_mod.SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _fan_out(**overrides) -> dict:
    return {
        "fan_out": {
            "enabled": True,
            "mode": "per_device",
            "chunk_size": 1,
            "max_concurrency": 10,
            **overrides,
        }
    }


def _marker(node_id: str) -> dict:
    return node(
        node_id,
        "update-attribute",
        {
            "attributes": [
                {"mode": "fixed", "destination_path": "device.hostname", "fixed_value": "seen"}
            ]
        },
    )


def _run(session, admin_user, ssh_credential, devices, **fan_overrides) -> FinishedRun:
    """get-from-list (fan-out) -> run-command -> Fan In -> marker, started through Hatchet."""
    wf = build_linear_workflow(
        session,
        creator_id=admin_user.id,
        nodes=[
            node(
                "list", "get-from-list", faults.list_config(*devices, **_fan_out(**fan_overrides))
            ),
            node(
                "cmd",
                "run-command",
                {
                    "credential_reference": ssh_credential,
                    "commands": ["show clock"],
                    "parser": "none",
                },
            ),
            node("join", "fan-in", {}),
            _marker("after"),
        ],
        edges=[edge("list", "cmd"), edge("cmd", "join"), edge("join", "after")],
    )
    return run_and_wait(session, wf.id, admin_user.id)


def test_f1_one_child_fails_the_others_succeed(session, admin_user, ssh_credential) -> None:
    healthy = faults.healthy_devices(3)
    bad = faults.unreachable_device()

    finished = _run(session, admin_user, ssh_credential, (*healthy, bad))

    names = {d.name for d in healthy}
    assert finished.steps["cmd"].status == "partial"
    assert finished.devices("cmd", "success") == names
    assert finished.devices("cmd", "failure") == {bad.name}
    # Fan In and everything after it run once, on the survivors.
    assert finished.devices("join", "success") == names
    assert finished.devices("after", "success") == names
    # A partial step does not fail the run: the failure is reported per device, not per run.
    assert finished.run.status == "success"
    by_device = {tuple(g.device_names): g.status for g in finished.groups}
    assert by_device == {**{(d.name,): "success" for d in healthy}, (bad.name,): "failed"}


def test_f6_chunked_a_failed_device_does_not_take_its_chunk_down(
    session, admin_user, ssh_credential
) -> None:
    """Chunk 1 holds a healthy and a bad device, chunk 2 two healthy ones (the Q3 contract)."""
    ok1, ok2, ok3 = faults.healthy_devices(3)
    bad = faults.unreachable_device()

    finished = _run(
        session, admin_user, ssh_credential, (ok1, bad, ok2, ok3), mode="chunked", chunk_size=2
    )

    assert finished.devices("cmd", "success") == {ok1.name, ok2.name, ok3.name}
    assert finished.devices("cmd", "failure") == {bad.name}
    assert finished.devices("after", "success") == {ok1.name, ok2.name, ok3.name}
    by_chunk = {tuple(g.device_names): g.status for g in finished.groups}
    assert by_chunk == {(ok1.name, bad.name): "partial", (ok2.name, ok3.name): "success"}


def test_f9_sequential_children_still_finish_after_a_failed_one(
    session, admin_user, ssh_credential
) -> None:
    """``max_concurrency: 1`` with the bad device first: the three after it still run."""
    healthy = faults.healthy_devices(3)
    bad = faults.unreachable_device()

    finished = _run(session, admin_user, ssh_credential, (bad, *healthy), max_concurrency=1)

    assert finished.devices("cmd", "success") == {d.name for d in healthy}
    assert finished.devices("cmd", "failure") == {bad.name}
    assert finished.run.status == "success"


def test_f3_every_child_fails(session, admin_user, ssh_credential) -> None:
    bad = (faults.unreachable_device("itest-bad-1"), faults.refused_device("itest-bad-2"))

    finished = _run(session, admin_user, ssh_credential, bad)

    assert finished.run.status == "failed"
    assert finished.statuses() == {
        "list": "success",
        "cmd": "failed",
        "join": "skipped",
        "after": "skipped",
    }
    assert finished.devices("cmd", "success") == set()
    assert finished.devices("cmd", "failure") == {d.name for d in bad}
    assert {g.status for g in finished.groups} == {"failed"}


@pytest.mark.mutations
@pytest.mark.usefixtures("require_gitea")
def test_f5_git_steps_after_fan_in_commit_the_survivors_once(
    session, admin_user, ssh_credential, git_repository, tmp_path
) -> None:
    """Backups of three devices and one dead one: three files, one commit, one run."""
    healthy = faults.healthy_devices(3)
    bad = faults.unreachable_device()
    subdir = f"itest/{uuid.uuid4().hex[:8]}"
    marker = f"itest-{uuid.uuid4().hex[:8]}"

    with scratch_repository(session, git_repository) as scratch:
        wf = build_linear_workflow(
            session,
            creator_id=admin_user.id,
            nodes=[
                node(
                    "list",
                    "get-from-list",
                    faults.list_config(*healthy, bad, **_fan_out()),
                ),
                node(
                    "cfg",
                    "get-device-configs",
                    {"credential_reference": ssh_credential, "config_format": "running"},
                ),
                node("join", "fan-in", {}),
                node(
                    "store",
                    "store-artifact",
                    {
                        "destination": "git",
                        "git_repository_id": scratch["id"],
                        "repository_subdirectory": subdir,
                        "content_source": "running_config",
                        "filename_template": "{device.name}.running.cfg",
                    },
                ),
                node(
                    "push",
                    "git-push",
                    {
                        "git_repository_id": scratch["id"],
                        "commit_before_push": True,
                        "commit_message_template": f"{marker} {{timestamp}}",
                    },
                ),
            ],
            edges=[
                edge("list", "cfg"),
                edge("cfg", "join"),
                edge("join", "store"),
                edge("store", "push"),
            ],
        )

        finished = run_and_wait(session, wf.id, admin_user.id)

        assert finished.run.status == "success"
        assert finished.steps["cfg"].status == "partial"
        assert finished.devices("cfg", "failure") == {bad.name}

        remote, path = fresh_clone(scratch["repository"], tmp_path)
        written = {p.name for p in (path / subdir).glob("*")}
        assert written == {f"{d.name}.running.cfg" for d in healthy}, "the dead device has no file"
        commits = list(remote.iter_commits(f"origin/main..origin/{scratch['branch']}"))
        assert len(commits) == 1, "Store and Git Push ran once on the merged set, not per child"
        assert commits[0].message.startswith(marker)


@pytest.mark.usefixtures("require_mattermost")
def test_f10_failure_handle_notifies_only_about_the_failed_device(
    session, admin_user, ssh_credential, mattermost_source, mattermost_session
) -> None:
    """``notify-on-error`` on the ``failure`` handle: one post, naming the bad device only."""
    healthy = faults.healthy_devices(3)
    bad = faults.unreachable_device()
    marker = f"itest-{uuid.uuid4().hex[:8]}"
    started_ms = now_ms()
    wf = build_linear_workflow(
        session,
        creator_id=admin_user.id,
        nodes=[
            node("list", "get-from-list", faults.list_config(*healthy, bad, **_fan_out())),
            node(
                "cmd",
                "run-command",
                {
                    "credential_reference": ssh_credential,
                    "commands": ["show clock"],
                    "parser": "none",
                },
            ),
            node(
                "notify",
                "notify-on-error",
                {
                    "message": f"{marker} {{device.name}} failed at {{error.step_id}}",
                    "notify_local": False,
                    "notify_mattermost": True,
                    "mattermost_source_id": mattermost_source,
                    "team_name": mattermost_session.team,
                    "channel_name": mattermost_session.channel,
                },
            ),
        ],
        edges=[edge("list", "cmd"), edge("cmd", "notify", source_handle="failure")],
    )

    finished = run_and_wait(session, wf.id, admin_user.id)

    assert finished.devices("cmd", "failure") == {bad.name}
    posts = [m for m in mattermost_session.posts_since(started_ms) if marker in m]
    assert posts == [f"{marker} {bad.name} failed at run-command"]

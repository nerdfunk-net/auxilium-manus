"""Write, commit, push and read back through workflow steps (plan R1, R3, R6).

Everything happens on a scratch branch ``itest/<uuid>`` that is deleted afterwards; ``main``
is never touched. The push is checked from a *fresh clone* in a second git data root, so a file
that only exists in the first working tree would not pass.

Needs three healthy lab devices (``LAB_DEVICE_HOSTS``) and the lab Gitea.
"""

from __future__ import annotations

import json
import uuid

import pytest

import core.database as db_mod
import services.git.paths as git_paths
from core.config import settings
from repositories.run_repository import RunRepository
from services.execution.step_runner import StepRunner
from tests.integration.helpers import faults, gallery
from tests.integration.helpers.aio import run as arun
from tests.integration.helpers.git_scratch import fresh_clone, push_files, scratch_repository
from tests.integration.helpers.seed import _delete_credential_by_name, seed_git_repository
from tests.integration.helpers.workflows import build_linear_workflow, make_run, node

pytestmark = [
    pytest.mark.integration,
    pytest.mark.mutations,
    pytest.mark.usefixtures("require_postgres", "require_gitea", "clean_tables"),
]


@pytest.fixture
def session():
    s = db_mod.SessionLocal()
    try:
        yield s
    finally:
        s.close()


@pytest.fixture(autouse=True)
def git_data_root(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_directory", tmp_path)
    root = tmp_path / "git-data"
    root.mkdir()
    monkeypatch.setattr(git_paths, "_GIT_DATA_ROOT", root)
    return root


def _execute(session, admin_user, nodes):
    wf = build_linear_workflow(session, creator_id=admin_user.id, nodes=nodes)
    run = make_run(session, workflow=wf, triggered_by_id=admin_user.id)

    async def _body():
        runner = StepRunner(session)
        try:
            return await runner.execute_all(run=run, workflow=wf)
        finally:
            await runner.close_device_sessions()

    arun(_body())
    return {r.step_node_id: r for r in RunRepository(session).get_step_results_for_run(run.id)}


def test_r1_r3_backup_is_written_committed_and_pushed_once(
    session, admin_user, ssh_credential, git_repository, tmp_path
) -> None:
    healthy = faults.healthy_devices(3)
    subdir = f"itest/{uuid.uuid4().hex[:8]}"
    marker = f"itest-{uuid.uuid4().hex[:8]}"

    with scratch_repository(session, git_repository) as scratch:
        results = _execute(
            session,
            admin_user,
            [
                node("list", "get-from-list", faults.list_config(*healthy)),
                node(
                    "cfg",
                    "get-device-configs",
                    {"credential_reference": ssh_credential, "config_format": "running"},
                ),
                node(
                    "store",
                    "store-artifact",
                    {
                        "destination": "git",
                        "git_repository_id": scratch["id"],
                        "repository_subdirectory": subdir,
                        "content_source": "running_config",
                        "filename_template": "{device.name}.running.cfg",
                        "commit_after_write": False,
                        "push_after_write": False,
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
        )

        assert {k: v.status for k, v in results.items()} == dict.fromkeys(results, "success")

        remote, path = fresh_clone(scratch["repository"], tmp_path)
        files = {p.name: p.read_text() for p in (path / subdir).glob("*.running.cfg")}
        assert set(files) == {f"{d.name}.running.cfg" for d in healthy}
        assert all(text.strip() for text in files.values()), "a backup file is empty"

        new_commits = list(remote.iter_commits(f"origin/main..origin/{scratch['branch']}"))
        assert len(new_commits) == 1, "one commit per run, not one per device"
        assert new_commits[0].message.startswith(marker)


def test_r6_wrong_token_fails_the_step_and_the_token_is_never_stored(
    session, admin_user, git_repository
) -> None:
    cfg_url = git_repository["repository"]["url"]
    wrong_token = f"itest-wrong-{uuid.uuid4().hex}"
    name = f"itest-wrongtoken-{uuid.uuid4().hex[:6]}"
    seeded = seed_git_repository(
        session,
        name=name,
        url=cfg_url,
        branch="main",
        token=wrong_token,
        credential_name=f"{name}-cred",
        verify_ssl=git_repository["repository"].get("verify_ssl", False),
    )
    try:
        results = _execute(
            session,
            admin_user,
            [node("pull", "git-pull", {"git_repository_id": seeded["id"]})],
        )
    finally:
        from services.git.repository_service import GitRepositoryService

        GitRepositoryService(session).delete_repository(seeded["id"], hard_delete=True)
        _delete_credential_by_name(session, f"{name}-cred")

    pull = results["pull"]
    assert pull.status == "failed"
    stored = json.dumps(pull.output, default=str) + str(pull.error_message) + str(pull.failure)
    assert wrong_token not in stored


STATIC_TEMPLATE = {
    "id": 1,
    "name": "itest-static",
    "template_type": "jinja2",
    "category": "netmiko",
    "content": "snmp-server contact itest-static\n",
}
DEVICE = faults.ListDevice("itest-dev", "192.0.2.50")


def _names(result, handle: str) -> set[str]:
    outcome = (result.output or {}).get("outcomes", {}).get(handle) or {}
    return {d["name"] for d in outcome.get("devices", {}).values()}


def _store_and_push(session, admin_user, scratch, template_id: int, message: str):
    return _execute(
        session,
        admin_user,
        [
            node("list", "get-from-list", faults.list_config(DEVICE)),
            node("render", "render-jinja-template", {"template_id": template_id}),
            node(
                "store",
                "store-artifact",
                {
                    "destination": "git",
                    "git_repository_id": scratch["id"],
                    "repository_subdirectory": "static",
                    "content_source": "rendered_template",
                    "source_step_node_id": "render",
                    "filename_template": "{device.name}.cfg",
                },
            ),
            node(
                "push",
                "git-push",
                {"git_repository_id": scratch["id"], "commit_message_template": message},
            ),
        ],
    )


def _new_commits(scratch, base_branch: str, tmp_path, name: str) -> list[str]:
    remote, _path = fresh_clone(scratch["repository"], tmp_path / name)
    revisions = f"origin/{base_branch}..origin/{scratch['branch']}"
    return [c.message.strip() for c in remote.iter_commits(revisions)]


def test_r2_a_pulled_file_is_read_into_an_attribute(
    session, admin_user, git_repository, tmp_path
) -> None:
    """Someone else pushes a JSON file; ``git-pull`` fetches it and ``read-from-file`` reads it."""
    with scratch_repository(session, git_repository) as scratch:
        document = {"site": "itest", "vlans": [10, 20]}
        push_files(
            scratch["repository"], tmp_path / "other", {"data/itest.json": json.dumps(document)}
        )

        results = _execute(
            session,
            admin_user,
            [
                node("list", "get-from-list", faults.list_config(DEVICE)),
                node("pull", "git-pull", {"git_repository_id": scratch["id"]}),
                node(
                    "read",
                    "read-from-file",
                    {
                        "source": "git",
                        "git_repository_id": scratch["id"],
                        "path": "data/itest.json",
                        "format": "auto",
                        "destination_path": "data",
                    },
                ),
            ],
        )

        assert {k: v.status for k, v in results.items()} == dict.fromkeys(results, "success")
        (device,) = (results["read"].output or {})["outcomes"]["success"]["devices"].values()
        assert device["attribute_bags"]["data"] == document


def test_r4_unchanged_content_makes_no_second_commit(
    session, admin_user, git_repository, tmp_path
) -> None:
    """A second run that writes the same file adds no (empty) commit and reports no error."""
    with scratch_repository(session, git_repository) as scratch:
        template_id = gallery.create_templates(session, [STATIC_TEMPLATE], admin_user.id)[1]
        base = git_repository["repository"]["branch"]

        first = _store_and_push(
            session, admin_user, scratch, template_id, "itest first {timestamp}"
        )
        after_first = _new_commits(scratch, base, tmp_path, "one")
        second = _store_and_push(
            session, admin_user, scratch, template_id, "itest second {timestamp}"
        )
        after_second = _new_commits(scratch, base, tmp_path, "two")

        assert {k: v.status for k, v in first.items()} == dict.fromkeys(first, "success")
        assert {k: v.status for k, v in second.items()} == dict.fromkeys(second, "success")
        assert len(after_first) == 1
        assert after_first[0].startswith("itest first")
        assert after_second == after_first, "the second run added nothing"


def test_r5_a_push_after_the_remote_moved_is_rejected_and_overwrites_nothing(
    session, admin_user, git_repository, tmp_path
) -> None:
    with scratch_repository(session, git_repository) as scratch:
        template_id = gallery.create_templates(session, [STATIC_TEMPLATE], admin_user.id)[1]
        # A local commit that is not pushed yet (store-artifact commits, does not push).
        staged = _execute(
            session,
            admin_user,
            [
                node("list", "get-from-list", faults.list_config(DEVICE)),
                node("render", "render-jinja-template", {"template_id": template_id}),
                node(
                    "store",
                    "store-artifact",
                    {
                        "destination": "git",
                        "git_repository_id": scratch["id"],
                        "repository_subdirectory": "local",
                        "content_source": "rendered_template",
                        "source_step_node_id": "render",
                        "filename_template": "{device.name}.cfg",
                        "commit_after_write": True,
                        "commit_message_template": "itest local",
                    },
                ),
            ],
        )
        assert staged["store"].status == "success"
        # Someone else pushes to the same branch before this working tree does.
        moved = push_files(
            scratch["repository"],
            tmp_path / "other",
            {"other.txt": "someone else\n"},
            "itest moved",
        )

        results = _execute(
            session,
            admin_user,
            [
                node("list", "get-from-list", faults.list_config(DEVICE)),
                node(
                    "push",
                    "git-push",
                    {"git_repository_id": scratch["id"], "commit_before_push": False},
                ),
            ],
        )

        push = results["push"]
        assert push.status == "failed"
        assert _names(push, "failure") == {DEVICE.name}
        assert push.failure["kind"] == "push_rejected"
        assert push.failure["hint"] == "pull_first"
        (error,) = [
            d["errors"] for d in (push.output or {})["outcomes"]["failure"]["devices"].values()
        ][0]
        assert error["code"] == "git_operation_failed"
        assert "rejected" in error["message"]
        remote, _path = fresh_clone(scratch["repository"], tmp_path / "verify")
        history = [c.hexsha for c in remote.iter_commits(f"origin/{scratch['branch']}")]
        assert moved in history, "the other person's commit is still on the remote"
        messages = [c.message.strip() for c in remote.iter_commits(f"origin/{scratch['branch']}")]
        assert "itest local" not in messages, "the rejected local commit was not forced through"

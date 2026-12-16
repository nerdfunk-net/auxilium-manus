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
from tests.integration.helpers import faults
from tests.integration.helpers.aio import run as arun
from tests.integration.helpers.git_scratch import fresh_clone, scratch_repository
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

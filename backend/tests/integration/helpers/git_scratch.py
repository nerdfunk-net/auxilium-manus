"""A throwaway git branch (and a ``GitRepository`` row for it) on the lab Gitea.

Tests that push must never touch ``main``: they create ``itest/<uuid>`` from ``main``, point a
second repository row at it, and delete both in teardown.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from git import Repo
from sqlalchemy.orm import Session

import service_factory
import services.git.paths as git_paths
from services.credentials.credentials_service import discard_ephemeral_ssh_key
from services.git.auth import GitAuthenticationService
from services.git.env import build_git_env_overrides
from services.git.repository_service import GitRepositoryService
from tests.integration.helpers import env as env_helpers
from tests.integration.helpers.seed import _delete_credential_by_name, seed_git_repository


def delete_remote_branch(repo_dict: dict, branch: str) -> None:
    """Best-effort ``git push --delete`` for teardown; a missing branch is not an error."""
    auth = GitAuthenticationService()
    username, token, ssh_key_path = auth.resolve_credentials(repo_dict)
    try:
        env = build_git_env_overrides(repo_dict, username=username, token=token)
        git_service = service_factory.build_git_service()
        try:
            local = Repo(git_service.get_repo_path(repo_dict))
            with local.git.custom_environment(**env):
                local.git.push(repo_dict["url"], "--delete", branch)
        except Exception:  # noqa: BLE001 — best-effort teardown
            pass
    finally:
        discard_ephemeral_ssh_key(ssh_key_path)


@contextmanager
def scratch_repository(db: Session, base: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield a repository row (``{"id", "repository", ...}``) on a fresh branch off ``base``'s.

    The branch exists on the remote when the block starts and is gone when it ends.
    """
    cfg = env_helpers.git_repo()
    branch = f"itest/{uuid.uuid4().hex[:12]}"
    base_repo = dict(base["repository"])
    scratch_repo = {**base_repo, "branch": branch}

    git_service = service_factory.build_git_service()
    local = git_service.open_or_clone(base_repo)
    local.git.checkout("-b", branch)
    assert git_service.push(scratch_repo, repo=local).success

    credential = f"itest-git-{branch.split('/')[-1]}"
    seeded = seed_git_repository(
        db,
        name=f"itest-scratch-{branch.split('/')[-1]}",
        url=cfg.url,
        branch=branch,
        token=cfg.token,
        credential_name=credential,
        verify_ssl=cfg.verify_ssl,
    )
    try:
        yield {**seeded, "branch": branch}
    finally:
        GitRepositoryService(db).delete_repository(seeded["id"], hard_delete=True)
        _delete_credential_by_name(db, credential)
        delete_remote_branch(scratch_repo, branch)


def fresh_clone(repo_dict: dict[str, Any], tmp_path: Path) -> tuple[Repo, Path]:
    """Clone ``repo_dict`` into a git data root nobody has written to yet.

    A file that exists only in another working tree (the one a step wrote to) is not there.
    """
    root = tmp_path / "git-data-verify"
    root.mkdir(parents=True)
    original = git_paths._GIT_DATA_ROOT
    git_paths._GIT_DATA_ROOT = root
    try:
        git_service = service_factory.build_git_service()
        local = git_service.open_or_clone(repo_dict)
        return local, git_service.get_repo_path(repo_dict)
    finally:
        git_paths._GIT_DATA_ROOT = original


def push_files(
    repo_dict: dict[str, Any], tmp_path: Path, files: dict[str, str], message: str = "itest: files"
) -> str:
    """Commit ``files`` (path -> text) to ``repo_dict``'s branch from a clone of its own and push.

    Returns the new commit hash. This is "someone else" pushing: the working tree a workflow step
    uses is a different clone and does not see the change until it pulls.
    """
    local, path = fresh_clone(repo_dict, tmp_path)
    for relative, text in files.items():
        target = path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    local.index.add(list(files))
    commit = local.index.commit(message)
    assert service_factory.build_git_service().push(repo_dict, repo=local).success
    return commit.hexsha

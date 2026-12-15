"""Write side of the Git Files browser: edit one text file, commit and push it.

Same shape as ``services.workflow.workflow_git_service`` (write inside the repository, stage
the one file, commit, push), under the repository lease, with these additions: the save refuses
a checkout that already has staged or edited changes (they belong to another step), commits
only the one path (``git commit --only``), checks the file is still at the commit the editor
loaded, and on any failure restores that one path (never ``reset --hard`` of the shared tree), so
the checkout never stays ahead of the remote or dirty because of a save.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from git import GitCommandError, Repo

from core.domain_exceptions import ConflictError, ValidationFailedError
from services.git.config import set_git_author
from services.git.failure import GitOperationError, classify_git_exception
from services.git.file_browser_service import last_commit_info
from services.git.paths import validate_relative_glob, write_text_within_repo
from services.git.repo_lock import ensure_current_lease_held
from services.git.safe_read import SafeReadError, contain
from services.git.tree_scope import git_work_tree

logger = logging.getLogger(__name__)

MAX_SAVE_BYTES = 2 * 1024 * 1024
BASE_COMMIT_PATTERN = re.compile(r"[0-9a-fA-F]{7,40}")


class LocalCommitError(GitOperationError):
    """The commit failed in the local checkout; nothing was pushed."""


@dataclass(frozen=True)
class SaveResult:
    path: str
    commit_sha: str | None
    pushed: bool
    message: str


def _validated(path: str, content: str, message: str) -> tuple[str, str]:
    try:
        relative = validate_relative_glob(path, field="path").strip("/")
    except ValueError as exc:
        raise ValidationFailedError(str(exc)) from exc
    if not message.strip():
        raise ValidationFailedError("A commit message is required")
    if len(content.encode("utf-8")) > MAX_SAVE_BYTES:
        raise ValidationFailedError("File is too large to edit")
    return relative, message.strip()


def _check_not_stale(repo: Repo, relative: str, base_commit: str | None, exists: bool) -> None:
    """The file must still be at the commit the editor loaded (full hash or a 7+ digit prefix)."""
    current = last_commit_info(repo, relative)["hash"] if exists else ""
    base = (base_commit or "").strip()
    if base and BASE_COMMIT_PATTERN.fullmatch(base):
        try:
            base = repo.git.rev_parse("--verify", "--quiet", f"{base}^{{commit}}").strip()
        except GitCommandError:
            base = ""
    elif base:
        base = ""
    if base != current:
        raise ConflictError(
            "The file changed since you opened it; reload it and apply your edit again"
        )


def _require_clean_checkout(repo: Repo, relative: str, exists: bool) -> None:
    """Refuse when another step left staged changes, or the target path is edited / ignored."""
    if repo.git.diff("--cached", "--name-only").strip():
        raise ConflictError(
            "The repository checkout has staged changes from another operation; try again later"
        )
    literal = f":(literal){relative}"
    if repo.git.status("--porcelain", "--", literal).strip():
        raise ConflictError(
            "The file has uncommitted changes in the repository checkout; try again later"
        )
    tracked = bool(repo.git.ls_files("--", literal).strip())
    if not tracked:
        try:
            repo.git.check_ignore("-q", "--", relative)
        except GitCommandError:
            return  # exit status 1: not ignored
        raise ValidationFailedError("The repository ignores this path")


def _restore_path(repo: Repo, root: Path, relative: str, existed: bool) -> None:
    """Put one path back to HEAD (or remove it when it is new); other files stay as they are."""
    literal = f":(literal){relative}"
    try:
        if existed:
            repo.git.checkout("HEAD", "--", literal)
        else:
            if repo.git.ls_files("--cached", "--", literal).strip():
                repo.git.rm("-q", "--cached", "--", literal)
            contain(root, relative).unlink(missing_ok=True)
    except (GitCommandError, SafeReadError, OSError):
        logger.warning("Could not restore %s after a failed save", relative, exc_info=True)


def _commit_only(repository: dict[str, Any], repo: Repo, relative: str, message: str) -> str | None:
    """Stage and commit exactly *relative*; the new commit id, or None when nothing changed."""
    literal = f":(literal){relative}"
    repo.git.add("--", literal)
    if not repo.git.diff("--cached", "--name-only", "--", literal).strip():
        return None
    try:
        with set_git_author(repository, repo):
            repo.git.commit("--only", "--no-verify", "-m", message, "--", literal)
    except GitCommandError as exc:
        raise LocalCommitError(
            "Committing the change failed in the local checkout",
            failure=classify_git_exception(exc),
        ) from exc
    return repo.head.commit.hexsha


def save_file(
    repository: dict[str, Any],
    *,
    path: str,
    content: str,
    message: str,
    base_commit: str | None,
    username: str | None,
    git_service: Any,
) -> SaveResult:
    """Commit and push *content* as *path*; blocking (worker thread)."""
    relative, message = _validated(path, content, message)
    name = " ".join((username or "").split())
    full_message = f"{message}\n\nEdited in Auxilium Manus by {name}" if name else message
    with git_work_tree(repository, sync="strict") as tree:
        root = tree.path
        try:
            existing = contain(root, relative).is_file()
        except SafeReadError as exc:
            raise ValidationFailedError("Path cannot be written") from exc
        repo = git_service.open_or_clone(repository)
        ensure_current_lease_held()
        _require_clean_checkout(repo, relative, existing)
        previous_head = repo.head.commit.hexsha if repo.head.is_valid() else None
        _check_not_stale(repo, relative, base_commit, existing)
        try:
            write_text_within_repo(root, relative, content)
        except OSError as exc:
            raise ValidationFailedError("Path cannot be written") from exc
        try:
            commit_sha = _commit_only(repository, repo, relative, full_message)
        except BaseException:
            _restore_path(repo, root, relative, existing)
            raise
        if commit_sha is None:
            _restore_path(repo, root, relative, existing)
            return SaveResult(relative, None, False, "No changes to commit")
        pushed = git_service.push(repository, repo=repo)
        if not pushed.success:
            _undo_commit(repo, root, relative, existing, previous_head)
            raise GitOperationError(
                f"Push failed, your change was not saved: {pushed.message}",
                failure=pushed.failure,
            )
        return SaveResult(relative, commit_sha, bool(pushed.pushed), "Committed and pushed")


def _undo_commit(
    repo: Repo, root: Path, relative: str, existed: bool, previous_head: str | None
) -> None:
    """Drop the local commit (keeping the worktree) and put the saved path back."""
    if previous_head:
        try:
            repo.git.reset("--mixed", "-q", previous_head)
        except GitCommandError:
            logger.warning("Could not undo the local commit after a refused push", exc_info=True)
            return
    else:  # pragma: no cover - a repository without a commit has nothing to roll back to
        logger.warning("Push failed in a repository without a previous commit")
        return
    _restore_path(repo, root, relative, existed)

"""save_file: stale-edit check, commit + push, rollback on a refused push."""

from __future__ import annotations

import subprocess
from contextlib import contextmanager
from pathlib import Path

import pytest
from _git_repo_builder import git, make_repo_with_remote
from git import Repo

from core.domain_exceptions import ConflictError, ValidationFailedError
from services.git import file_save_service as fs
from services.git.failure import GitOperationError
from services.git.service import PushResult
from services.git.tree_scope import GitTree


class _FakeGit:
    """GitService stand-in doing real commits/pushes in a throwaway clone."""

    def __init__(self, work: Path, *, push_ok: bool = True) -> None:
        self.work, self.push_ok = work, push_ok

    def open_or_clone(self, _repository):
        return Repo(self.work)

    def push(self, _repository, repo):
        if not self.push_ok:
            return PushResult(success=False, message="rejected")
        repo.git.push("origin", "main")
        return PushResult(success=True, message="ok", pushed=True)


@pytest.fixture
def setup(tmp_path: Path, monkeypatch):
    work, bare = make_repo_with_remote(tmp_path)

    @contextmanager
    def fake_tree(_repository, sync="strict"):
        yield GitTree(path=work, head="", pulled=False, stale=False)

    monkeypatch.setattr(fs, "git_work_tree", fake_tree)
    return work, bare


def _head(work: Path) -> str:
    return git("rev-parse", "HEAD", cwd=work).stdout.strip()


def _save(work, content="changed\n", base=None, message="edit", ok=True, path="README.md"):
    return fs.save_file(
        {"id": 1},
        path=path,
        content=content,
        message=message,
        base_commit=base,
        username="alice",
        git_service=_FakeGit(work, push_ok=ok),
    )


def test_save_commits_and_pushes(setup) -> None:
    work, bare = setup
    base = _head(work)
    result = _save(work, base=base)
    assert result.pushed and result.commit_sha == _head(work) != base
    assert (work / "README.md").read_text() == "changed\n"
    assert (
        subprocess.run(
            ["git", "-C", str(bare), "rev-parse", "main"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        == result.commit_sha
    )
    body = Repo(work).head.commit.message
    assert body.startswith("edit") and "alice" in body


def test_save_commits_only_the_one_path(setup) -> None:
    work, _ = setup
    (work / "other.txt").write_text("staged by someone else\n")
    git("add", "other.txt", cwd=work)
    with pytest.raises(ConflictError):
        _save(work, base=_head(work))
    assert (work / "README.md").read_text() == "hello\n"
    assert git("diff", "--cached", "--name-only", cwd=work).stdout.strip() == "other.txt"


def test_save_refuses_a_path_edited_in_the_checkout(setup) -> None:
    work, _ = setup
    (work / "README.md").write_text("edited by a workflow\n")
    with pytest.raises(ConflictError):
        _save(work, base=_head(work))
    assert (work / "README.md").read_text() == "edited by a workflow\n"


def test_unrelated_edit_survives_save_and_refused_push(setup) -> None:
    work, _ = setup
    git("config", "user.name", "t", cwd=work)
    (work / "notes.txt").write_text("v1\n")
    git("add", "notes.txt", cwd=work)
    git("commit", "-m", "notes", cwd=work)
    git("push", "origin", "main", cwd=work)
    (work / "notes.txt").write_text("v2 unsaved workflow edit\n")
    base = git("log", "-1", "--format=%H", "--", "README.md", cwd=work).stdout.strip()
    assert _save(work, base=base).pushed
    assert (work / "notes.txt").read_text() == "v2 unsaved workflow edit\n"
    head = _head(work)
    new_base = git("log", "-1", "--format=%H", "--", "README.md", cwd=work).stdout.strip()
    with pytest.raises(GitOperationError):
        _save(work, content="again\n", base=new_base, ok=False)
    assert _head(work) == head
    assert (work / "README.md").read_text() == "changed\n"
    assert (work / "notes.txt").read_text() == "v2 unsaved workflow edit\n"


def test_commit_failure_after_write_restores_the_path(setup, monkeypatch) -> None:
    from git import GitCommandError

    work, _ = setup

    @contextmanager
    def broken_author(_repository, _repo):
        raise GitCommandError("commit", 1)
        yield  # pragma: no cover

    monkeypatch.setattr(fs, "set_git_author", broken_author)
    with pytest.raises(fs.LocalCommitError):
        _save(work, base=_head(work))
    assert (work / "README.md").read_text() == "hello\n"
    assert git("status", "--porcelain", cwd=work).stdout.strip() == ""


def test_failed_new_file_commit_leaves_nothing_behind(setup, monkeypatch) -> None:
    from git import GitCommandError

    work, _ = setup

    @contextmanager
    def broken_author(_repository, _repo):
        raise GitCommandError("commit", 1)
        yield  # pragma: no cover

    monkeypatch.setattr(fs, "set_git_author", broken_author)
    with pytest.raises(fs.LocalCommitError):
        _save(work, path="new.txt", content="x\n")
    assert not (work / "new.txt").exists()
    assert git("status", "--porcelain", cwd=work).stdout.strip() == ""


def test_save_refuses_an_ignored_path(setup) -> None:
    work, _ = setup
    (work / ".gitignore").write_text("secret.txt\n")
    git("add", ".gitignore", cwd=work)
    git("commit", "-m", "ignore", cwd=work)
    with pytest.raises(ValidationFailedError):
        _save(work, path="secret.txt", content="token\n")
    assert not (work / "secret.txt").exists()


@pytest.mark.parametrize("base", ["a", "abc", "0" * 7, "zzzzzzzz"])
def test_save_rejects_short_or_unknown_base(setup, base: str) -> None:
    work, _ = setup
    with pytest.raises(ConflictError):
        _save(work, base=base)


def test_newline_in_username_does_not_add_trailers(setup) -> None:
    work, _ = setup
    fs.save_file(
        {"id": 1}, path="README.md", content="n\n", message="m", base_commit=_head(work),
        username="bob\nSigned-off-by: eve", git_service=_FakeGit(work),
    )
    assert "\nSigned-off-by" not in Repo(work).head.commit.message


def test_save_accepts_short_base_commit(setup) -> None:
    work, _ = setup
    assert _save(work, base=_head(work)[:8]).pushed


def test_save_stale_base_conflicts(setup) -> None:
    work, _ = setup
    with pytest.raises(ConflictError):
        _save(work, base="0" * 40)
    assert (work / "README.md").read_text() == "hello\n"


def test_save_new_file_needs_no_base(setup) -> None:
    work, _ = setup
    assert _save(work, path="new/dir/a.txt", content="x\n").pushed
    assert (work / "new/dir/a.txt").read_text() == "x\n"


def test_save_without_change_is_noop(setup) -> None:
    work, _ = setup
    before = _head(work)
    result = _save(work, content="hello\n", base=before)
    assert result.commit_sha is None and _head(work) == before


def test_push_failure_rolls_back_local_commit(setup) -> None:
    work, _ = setup
    before = _head(work)
    with pytest.raises(GitOperationError):
        _save(work, base=before, ok=False)
    assert _head(work) == before
    assert (work / "README.md").read_text() == "hello\n"


@pytest.mark.parametrize(
    ("path", "message"), [("../x", "m"), (".git/config", "m"), ("a.txt", "  ")]
)
def test_save_validates_input(setup, path: str, message: str) -> None:
    work, _ = setup
    with pytest.raises(ValidationFailedError):
        _save(work, path=path, message=message)

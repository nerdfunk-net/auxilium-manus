"""A pull that stops on a conflict must not leave the shared checkout mid-merge."""

from __future__ import annotations

from pathlib import Path

from _git_repo_builder import git, make_working_repo
from git import Repo

from services.git.tree_scope import _abort_unfinished_merge


def test_unfinished_merge_is_aborted(tmp_path: Path) -> None:
    work = make_working_repo(tmp_path)
    git("checkout", "-b", "side", cwd=work)
    (work / "README.md").write_text("side\n")
    git("commit", "-am", "side", cwd=work)
    git("checkout", "main", cwd=work)
    (work / "README.md").write_text("main\n")
    git("commit", "-am", "main", cwd=work)
    try:
        git("merge", "side", cwd=work)
    except Exception:  # noqa: BLE001 - the conflict is the point
        pass
    repo = Repo(work)
    assert (work / ".git" / "MERGE_HEAD").exists()
    _abort_unfinished_merge(repo)
    assert not (work / ".git" / "MERGE_HEAD").exists()
    assert (work / "README.md").read_text() == "main\n"
    repo.close()


def test_no_merge_in_progress_is_a_noop(tmp_path: Path) -> None:
    work = make_working_repo(tmp_path)
    repo = Repo(work)
    _abort_unfinished_merge(repo)
    assert not (work / ".git" / "MERGE_HEAD").exists()
    repo.close()

"""GitFileBrowser read service against a real throwaway repository."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from _git_repo_builder import git, make_working_repo

from core.domain_exceptions import NotFoundError, ValidationFailedError
from services.git import file_browser_service as fb


@pytest.fixture
def root(tmp_path: Path) -> Path:
    repo = make_working_repo(tmp_path)
    (repo / "config" / "sub").mkdir()
    (repo / "config" / "sub" / "r2.cfg").write_text("hostname r2\n")
    (repo / "config" / "router1.cfg").write_text("hostname router1\nline\n")
    git("add", "-A", cwd=repo)
    git("commit", "-m", "edit router1, add r2", cwd=repo)
    return repo


def test_tree_lists_directories_only_without_git(root: Path) -> None:
    tree = fb.build_tree(root)
    names = [c["name"] for c in tree["children"]]
    assert names == ["config"]
    assert [c["path"] for c in tree["children"][0]["children"]] == ["config/sub"]


def test_tree_skips_symlinked_directories(root: Path) -> None:
    os.symlink(root / "config", root / "link")
    assert "link" not in [c["name"] for c in fb.build_tree(root)["children"]]


def test_list_directory_has_size_and_last_commit(root: Path) -> None:
    result = fb.list_directory(root, "config")
    assert [f["name"] for f in result["files"]] == ["router1.cfg"]
    entry = result["files"][0]
    assert entry["path"] == "config/router1.cfg"
    assert entry["size"] == len("hostname router1\nline\n")
    assert entry["last_commit"]["message"] == "edit router1, add r2"
    assert len(entry["last_commit"]["short_hash"]) == 8


def test_list_root_includes_files(root: Path) -> None:
    names = [f["name"] for f in fb.list_directory(root, "")["files"]]
    assert names == ["data.bin", "README.md"]


@pytest.mark.parametrize("bad", ["../x", "/etc", ".git"])
def test_list_directory_rejects_escape(root: Path, bad: str) -> None:
    with pytest.raises(ValidationFailedError):
        fb.list_directory(root, bad)


def test_list_missing_directory(root: Path) -> None:
    with pytest.raises(NotFoundError):
        fb.list_directory(root, "nope")


def test_read_file_working_tree_and_ref(root: Path) -> None:
    assert fb.read_file(root, "config/router1.cfg").content == "hostname router1\nline\n"
    first = fb.file_history(root, "config/router1.cfg")["commits"][-1]["hash"]
    assert fb.read_file(root, "config/router1.cfg", first).content == "hostname router1\n"


def test_read_binary_is_refused(root: Path) -> None:
    with pytest.raises(ValidationFailedError):
        fb.read_file(root, "data.bin")


def test_read_missing_and_bad_ref(root: Path) -> None:
    with pytest.raises(NotFoundError):
        fb.read_file(root, "nope.txt")
    with pytest.raises(ValidationFailedError):
        fb.read_file(root, "README.md", "deadbeef0000")


def test_read_symlink_is_refused(root: Path) -> None:
    os.symlink("/etc/hosts", root / "hosts")
    with pytest.raises((ValidationFailedError, NotFoundError)):
        fb.read_file(root, "hosts")


def test_read_bytes_returns_binary(root: Path) -> None:
    assert fb.read_bytes(root, "data.bin") == b"\x00\x01\x02\x03\xff\xfe"


def test_history_types_new_then_edit(root: Path) -> None:
    commits = fb.file_history(root, "config/router1.cfg")["commits"]
    assert [c["type"] for c in commits] == ["edit", "new"]
    assert commits[0]["message"] == "edit router1, add r2"


def test_history_deleted_type(root: Path) -> None:
    git("rm", "README.md", cwd=root)
    git("commit", "-m", "drop readme", cwd=root)
    assert fb.file_history(root, "README.md")["commits"][0]["type"] == "deleted"


def test_history_unknown_file(root: Path) -> None:
    with pytest.raises(NotFoundError):
        fb.file_history(root, "ghost.txt")


def test_search_glob_variants(root: Path) -> None:
    assert [f["path"] for f in fb.search_files(root, "*.cfg")["files"]] == [
        "config/router1.cfg",
        "config/sub/r2.cfg",
    ]
    assert [f["path"] for f in fb.search_files(root, "config/*.cfg")["files"]] == [
        "config/router1.cfg"
    ]


def test_search_never_returns_git_internals_or_escapes(root: Path) -> None:
    assert fb.search_files(root, "**/HEAD")["files"] == []
    with pytest.raises(ValidationFailedError):
        fb.search_files(root, "../*")


@pytest.fixture
def city_root(root: Path) -> Path:
    (root / "City A").mkdir()
    (root / "City A" / "Switch1.CFG").write_text("hostname s1\n")
    (root / "City B").mkdir()
    (root / "City B" / "other.txt").write_text("x\n")
    git("add", "-A", cwd=root)
    git("commit", "-m", "cities", cwd=root)
    return root


def _paths(root: Path, pattern: str, **kw) -> list[str]:
    return [f["path"] for f in fb.search_files(root, pattern, **kw)["files"]]


def test_search_matches_directory_name_with_wildcards(city_root: Path) -> None:
    assert _paths(city_root, "**City A**") == ["City A/Switch1.CFG"]
    assert _paths(city_root, "*City A*") == ["City A/Switch1.CFG"]
    assert _paths(city_root, "**/City A/**") == ["City A/Switch1.CFG"]


def test_search_is_case_insensitive_by_default(city_root: Path) -> None:
    assert _paths(city_root, "*city a*") == ["City A/Switch1.CFG"]
    assert "City A/Switch1.CFG" in _paths(city_root, "*.cfg")
    assert _paths(city_root, "city a/*.cfg") == ["City A/Switch1.CFG"]


def test_search_case_sensitive_option(city_root: Path) -> None:
    assert _paths(city_root, "*city a*", case_sensitive=True) == []
    assert _paths(city_root, "*.cfg", case_sensitive=True) == [
        "config/router1.cfg",
        "config/sub/r2.cfg",
    ]
    assert _paths(city_root, "*City A*", case_sensitive=True) == ["City A/Switch1.CFG"]


def test_ignored_files_are_not_listed_or_found(root: Path) -> None:
    (root / ".gitignore").write_text("secret.txt\n")
    (root / "secret.txt").write_text("token\n")
    (root / "local.txt").write_text("untracked but visible\n")
    names = [f["name"] for f in fb.list_directory(root, "")["files"]]
    assert "secret.txt" not in names and "local.txt" in names
    assert [f["path"] for f in fb.search_files(root, "secret*")["files"]] == []


def test_search_reports_truncated_when_the_scan_cap_stops_it(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fb, "MAX_SEARCH_SCAN", 2)
    result = fb.search_files(root, "*.cfg")
    assert result["truncated"] is True


def test_tree_with_a_deep_chain_is_truncated_not_an_error(root: Path) -> None:
    deep = root.joinpath(*[f"d{i}" for i in range(fb.MAX_TREE_DEPTH + 20)])
    deep.mkdir(parents=True)
    (deep / "f.txt").write_text("x\n")
    tree = fb.build_tree(root)
    assert tree["truncated"] is True
    depth, node = 0, tree
    while node["children"]:
        node = node["children"][0] if node["path"] else next(
            c for c in node["children"] if c["name"].startswith("d")
        )
        depth += 1
    assert depth <= fb.MAX_TREE_DEPTH + 1


def test_last_commits_come_from_one_pass_and_match_single_lookup(root: Path) -> None:
    from git import Repo

    repo = Repo(root)
    paths = ["README.md", "config/router1.cfg", "config/sub/r2.cfg"]
    batch = fb.last_commits(repo, paths)
    assert {p: batch[p]["hash"] for p in paths} == {
        p: fb.last_commit_info(repo, p)["hash"] for p in paths
    }
    repo.close()


def test_symlink_blob_at_a_ref_is_refused(root: Path) -> None:
    os.symlink("README.md", root / "alias")
    git("add", "alias", cwd=root)
    git("commit", "-m", "add alias", cwd=root)
    with pytest.raises(ValidationFailedError):
        fb.read_file(root, "alias", "HEAD")


def test_download_that_grew_past_the_cap_is_refused(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fb, "MAX_DOWNLOAD_BYTES", 5)
    real_fstat = os.fstat

    class _Small:
        def __init__(self, info):
            self.st_mode, self.st_size = info.st_mode, 1

    monkeypatch.setattr(fb.os, "fstat", lambda fd: _Small(real_fstat(fd)))
    with pytest.raises(ValidationFailedError):
        fb.read_bytes(root, "README.md")

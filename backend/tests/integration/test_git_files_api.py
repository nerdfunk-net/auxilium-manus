"""The Git Files API on a scratch branch: browse, read, history, search, edit (doc/GIT_FILES.md).

The files are pushed by "someone else" (a separate clone); the app reads and edits them through
``/api/git/{repo_id}/...``, and a fresh clone shows what really reached the remote.
"""

from __future__ import annotations

import pytest

import core.database as db_mod
import services.git.paths as git_paths
from tests.integration.helpers.api import API, bearer, lab_user, token_of
from tests.integration.helpers.git_scratch import fresh_clone, push_files, scratch_repository

pytestmark = [
    pytest.mark.integration,
    pytest.mark.mutations,
    pytest.mark.usefixtures("require_postgres", "require_gitea", "clean_tables"),
]

FILES = {"configs/a.cfg": "hostname a\n", "configs/b.cfg": "hostname b\n"}


@pytest.fixture
def repo(api_client, git_repository, tmp_path, monkeypatch):
    """A scratch branch with two files; yields (repo id, repo dict, first commit, admin headers)."""
    root = tmp_path / "git-data"
    root.mkdir()
    monkeypatch.setattr(git_paths, "_GIT_DATA_ROOT", root)
    with db_mod.SessionLocal() as db, scratch_repository(db, git_repository) as scratch:
        first = push_files(scratch["repository"], tmp_path / "seed", FILES, "add configs")
        with lab_user("admin") as admin:
            headers = bearer(token_of(api_client, admin))
            yield scratch["id"], scratch["repository"], first, headers, admin, scratch["branch"]


def _get(client, repo_id, headers, endpoint, **params):
    return client.get(f"{API}/git/{repo_id}{endpoint}", headers=headers, params=params)


def _put(client, repo_id, headers, **body):
    return client.put(f"{API}/git/{repo_id}/file", headers=headers, json=body)


def test_browsing_reading_history_and_search(api_client, repo) -> None:
    repo_id, _repo, first, headers, _admin, _branch = repo

    tree = _get(api_client, repo_id, headers, "/tree").json()
    assert "configs" in [c["name"] for c in tree["children"]]

    files = _get(api_client, repo_id, headers, "/files", dir="configs").json()["files"]
    assert [f["name"] for f in files] == ["a.cfg", "b.cfg"]
    assert files[0]["last_commit"]["hash"] == first
    assert files[0]["last_commit"]["message"] == "add configs"

    content = _get(api_client, repo_id, headers, "/file", path="configs/a.cfg").json()
    assert content["content"] == "hostname a\n"
    assert content["last_commit"]["hash"] == first

    history = _get(api_client, repo_id, headers, "/file/history", path="configs/a.cfg").json()
    assert [(c["hash"], c["type"]) for c in history["commits"]] == [(first, "new")]

    found = _get(api_client, repo_id, headers, "/search", pattern="*.cfg").json()["files"]
    assert {f["path"] for f in found} >= {"configs/a.cfg", "configs/b.cfg"}


def test_an_edit_is_committed_pushed_and_recorded_in_the_history(
    api_client, repo, tmp_path
) -> None:
    repo_id, repo_dict, first, headers, admin, branch = repo

    saved = _put(
        api_client,
        repo_id,
        headers,
        path="configs/a.cfg",
        content="hostname a-edited\n",
        message="edit a",
        base_commit=first,
    )

    assert saved.status_code == 200
    assert saved.json()["pushed"] is True
    remote, path = fresh_clone(repo_dict, tmp_path / "verify")
    assert (path / "configs/a.cfg").read_text() == "hostname a-edited\n"
    tip = remote.head.commit
    assert tip.hexsha == saved.json()["commit_sha"]
    assert tip.message.startswith("edit a")
    assert f"Edited in Auxilium Manus by {admin.username}" in tip.message
    history = _get(api_client, repo_id, headers, "/file/history", path="configs/a.cfg").json()
    assert [c["type"] for c in history["commits"]] == ["edit", "new"]
    assert (
        _get(api_client, repo_id, headers, "/file", path="configs/a.cfg").json()["content"]
        == "hostname a-edited\n"
    )


def test_an_edit_of_a_file_that_changed_meanwhile_is_refused(api_client, repo, tmp_path) -> None:
    repo_id, repo_dict, first, headers, _admin, _branch = repo
    ok = _put(
        api_client,
        repo_id,
        headers,
        path="configs/a.cfg",
        content="hostname winner\n",
        message="first",
        base_commit=first,
    )
    assert ok.status_code == 200

    stale = _put(
        api_client,
        repo_id,
        headers,
        path="configs/a.cfg",
        content="hostname stale\n",
        message="second",
        base_commit=first,
    )

    assert stale.status_code == 409
    _remote, path = fresh_clone(repo_dict, tmp_path / "verify")
    assert (path / "configs/a.cfg").read_text() == "hostname winner\n", (
        "the stale edit is not saved"
    )


def test_a_new_file_needs_no_base_commit(api_client, repo, tmp_path) -> None:
    repo_id, repo_dict, _first, headers, _admin, _branch = repo

    created = _put(
        api_client,
        repo_id,
        headers,
        path="configs/new.cfg",
        content="hostname new\n",
        message="new",
    )

    assert created.status_code == 200
    _remote, path = fresh_clone(repo_dict, tmp_path / "verify")
    assert (path / "configs/new.cfg").read_text() == "hostname new\n"


def test_a_viewer_may_read_but_not_edit(api_client, repo, tmp_path) -> None:
    repo_id, repo_dict, first, _headers, _admin, _branch = repo
    with lab_user("viewer") as viewer:
        headers = bearer(token_of(api_client, viewer))

        assert _get(api_client, repo_id, headers, "/file", path="configs/a.cfg").status_code == 200
        denied = _put(
            api_client,
            repo_id,
            headers,
            path="configs/a.cfg",
            content="x\n",
            message="no",
            base_commit=first,
        )

        assert denied.status_code == 403
    _remote, path = fresh_clone(repo_dict, tmp_path / "verify")
    assert (path / "configs/a.cfg").read_text() == "hostname a\n"


@pytest.mark.parametrize("path", ["../outside.cfg", "/etc/passwd", "configs/../../outside.cfg"])
def test_a_path_outside_the_repository_is_refused(api_client, repo, path) -> None:
    repo_id, _repo_dict, _first, headers, _admin, _branch = repo

    read = _get(api_client, repo_id, headers, "/file", path=path)
    write = _put(api_client, repo_id, headers, path=path, content="x\n", message="escape")

    assert read.status_code in {400, 404, 422}
    assert write.status_code in {400, 404, 422}

"""TestClient coverage for routers/git/browser.py against a real throwaway repository."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import pytest
from _auth_helpers import make_auth_db, token_payload
from _git_repo_builder import git, make_working_repo
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from core.auth import get_current_user, verify_token
from core.database import get_db
from core.domain_exceptions import DomainError
from core.models.users import User
from core.regex_isolated import RegexOutcome
from routers.git import browser
from services.auth.rbac_service import RBACService
from services.git.file_save_service import SaveResult


@pytest.fixture
def work(tmp_path: Path) -> Path:
    repo = make_working_repo(tmp_path)
    (repo / "config" / "router1.cfg").write_text("hostname router1\nline\n")
    git("add", "-A", cwd=repo)
    git("commit", "-m", "edit router1", cwd=repo)
    return repo


@pytest.fixture
def client(work: Path, monkeypatch) -> TestClient:
    monkeypatch.setattr(RBACService, "has_permission", lambda self, *_a, **_k: True)
    repository = {"id": 1, "name": "r", "is_active": True, "url": "x"}
    monkeypatch.setattr(
        browser.GitRepositoryService, "get_repository", lambda self, _id: repository
    )

    @contextmanager
    def fake_checkout(_repository, refresh=True):
        assert refresh is False
        yield work

    monkeypatch.setattr(browser, "git_checkout", fake_checkout)
    app = FastAPI()

    @app.exception_handler(DomainError)
    async def _domain(_req, exc):  # noqa: ANN001
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    app.include_router(browser.router, prefix="/api")
    user = User(username="alice", password_hash="h", is_active=True)
    user.id = 1
    app.dependency_overrides[verify_token] = lambda: token_payload()
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: make_auth_db()
    return TestClient(app)


def test_tree_and_files(client: TestClient) -> None:
    assert client.get("/api/git/1/tree").json()["children"][0]["name"] == "config"
    files = client.get("/api/git/1/files", params={"dir": "config"}).json()["files"]
    assert files[0]["name"] == "router1.cfg"


def test_file_content_and_ref(client: TestClient) -> None:
    body = client.get("/api/git/1/file", params={"path": "config/router1.cfg"}).json()
    assert body["content"] == "hostname router1\nline\n"
    assert body["last_commit"]["message"] == "edit router1"
    first = client.get("/api/git/1/file/history", params={"path": "config/router1.cfg"}).json()
    old = first["commits"][-1]["hash"]
    again = client.get("/api/git/1/file", params={"path": "config/router1.cfg", "ref": old})
    assert again.json()["content"] == "hostname router1\n"


def test_errors_map_to_4xx(client: TestClient) -> None:
    assert client.get("/api/git/1/file", params={"path": "../etc"}).status_code == 400
    assert client.get("/api/git/1/file", params={"path": "nope"}).status_code == 404
    assert client.get("/api/git/1/file", params={"path": "data.bin"}).status_code == 400
    assert (
        client.get("/api/git/1/file", params={"path": "README.md", "ref": "--x"}).status_code == 400
    )


def test_download_is_attachment(client: TestClient) -> None:
    response = client.get("/api/git/1/file/download", params={"path": "data.bin"})
    assert response.content == b"\x00\x01\x02\x03\xff\xfe"
    assert response.headers["content-disposition"].startswith('attachment; filename="data.bin"')


def test_search(client: TestClient) -> None:
    found = client.get("/api/git/1/search", params={"pattern": "*.cfg"}).json()
    assert [f["path"] for f in found["files"]] == ["config/router1.cfg"]


def test_put_file_passes_user_and_returns_result(client: TestClient, monkeypatch) -> None:
    seen: dict = {}

    def fake_save(repository, **kwargs):
        seen.update(kwargs)
        return SaveResult(kwargs["path"], "abc", True, "ok")

    monkeypatch.setattr(browser, "save_file", fake_save)
    monkeypatch.setattr(browser.service_factory, "build_git_service", lambda: object())
    response = client.put(
        "/api/git/1/file",
        json={"path": "a.txt", "content": "x", "message": "m", "base_commit": "abc1234"},
    )
    assert response.status_code == 200 and response.json()["commit_sha"] == "abc"
    assert seen["username"] == "alice" and seen["base_commit"] == "abc1234"


def test_put_rejects_unknown_fields_and_bad_path(client: TestClient) -> None:
    base = {"path": "a.txt", "content": "x", "message": "m"}
    assert client.put("/api/git/1/file", json={**base, "extra": 1}).status_code == 422
    assert client.put("/api/git/1/file", json={**base, "path": "../a"}).status_code == 422


def test_put_requires_write_permission(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(
        RBACService, "has_permission", lambda self, _u, resource, action: action == "read"
    )
    response = client.put("/api/git/1/file", json={"path": "a", "content": "", "message": "m"})
    assert response.status_code == 403


SENSITIVE = ["templates", "agent", "workflow_steps", "workflows", "cicd_pipeline"]
OPEN = ["device_configs", "cockpit_configs", "csv_imports", "csv_exports", "batfish"]


def _repository_of(monkeypatch, category: str | None) -> None:
    repository = {"id": 1, "name": "r", "is_active": True, "url": "x", "category": category}
    monkeypatch.setattr(
        browser.GitRepositoryService, "get_repository", lambda self, _id: repository
    )


def _put(client: TestClient, monkeypatch) -> tuple:
    calls: list = []

    def fake_save(repository, **kwargs):
        calls.append(repository)
        return SaveResult(kwargs["path"], "abc", True, "ok")

    monkeypatch.setattr(browser, "save_file", fake_save)
    monkeypatch.setattr(browser.service_factory, "build_git_service", lambda: object())
    response = client.put(
        "/api/git/1/file", json={"path": "a.txt", "content": "x", "message": "m"}
    )
    return response, calls


@pytest.mark.parametrize("category", SENSITIVE)
def test_a_writer_may_not_edit_a_sensitive_repository(
    client: TestClient, monkeypatch, category: str
) -> None:
    _repository_of(monkeypatch, category)
    monkeypatch.setattr(RBACService, "has_role", lambda self, _u, role: False)
    response, calls = _put(client, monkeypatch)
    assert response.status_code == 403
    assert category in response.json()["detail"]
    assert calls == []  # nothing was written


@pytest.mark.parametrize("category", SENSITIVE)
def test_an_admin_may_edit_a_sensitive_repository(
    client: TestClient, monkeypatch, category: str
) -> None:
    _repository_of(monkeypatch, category)
    asked: list[tuple[int, str]] = []

    def has_role(self, user_id: int, role: str) -> bool:
        asked.append((user_id, role))
        return user_id == 1 and role == "admin"  # alice, the signed-in user, is the admin

    monkeypatch.setattr(RBACService, "has_role", has_role)
    response, calls = _put(client, monkeypatch)
    assert response.status_code == 200
    assert len(calls) == 1
    assert asked == [(1, "admin")]  # the role of the user who is editing, nobody else's


@pytest.mark.parametrize("category", OPEN)
def test_a_writer_may_edit_any_other_repository(
    client: TestClient, monkeypatch, category: str
) -> None:
    _repository_of(monkeypatch, category)
    monkeypatch.setattr(RBACService, "has_role", lambda self, _u, role: False)
    response, calls = _put(client, monkeypatch)
    assert response.status_code == 200
    assert len(calls) == 1


def test_reading_a_sensitive_repository_needs_only_the_read_permission(
    client: TestClient, monkeypatch
) -> None:
    _repository_of(monkeypatch, "templates")
    monkeypatch.setattr(RBACService, "has_role", lambda self, _u, role: False)
    assert client.get("/api/git/1/tree").status_code == 200
    assert client.get("/api/git/1/file", params={"path": "README.md"}).status_code == 200


def test_the_write_permission_is_still_required_first(client: TestClient, monkeypatch) -> None:
    _repository_of(monkeypatch, "device_configs")
    monkeypatch.setattr(
        RBACService, "has_permission", lambda self, _u, resource, action: action == "read"
    )
    response, calls = _put(client, monkeypatch)
    assert response.status_code == 403
    assert calls == []


def test_regex_search_current_uses_the_isolated_child(client: TestClient) -> None:
    body = client.post(
        "/api/git/1/regex-search", json={"pattern": r"host.*r\w+1", "file_filter": "*.cfg"}
    ).json()
    assert body["mode"] == "current"
    assert [(h["path"], h["line_number"]) for h in body["hits"]] == [("config/router1.cfg", 1)]
    assert body["stopped_files"] == 0
    assert body["files_scanned"] == 1 and body["skipped_files"] == 0


def test_regex_search_reports_skipped_files_apart_from_searched_ones(client: TestClient) -> None:
    body = client.post("/api/git/1/regex-search", json={"pattern": "zzz-nothing"}).json()
    assert body["hits"] == []
    assert body["skipped_files"] >= 1  # data.bin is binary
    assert body["files_scanned"] >= 1


def test_regex_search_rejects_bad_input(client: TestClient) -> None:
    url = "/api/git/1/regex-search"
    assert client.post(url, json={"pattern": "("}).status_code == 400
    # An invalid pattern is refused even when the filter leaves nothing to scan.
    assert client.post(url, json={"pattern": "(", "directory": "nope"}).status_code == 400
    assert client.post(url, json={"pattern": "a", "extra": 1}).status_code == 422
    assert client.post(url, json={"pattern": "a", "directory": "../x"}).status_code == 400
    assert client.post(url, json={"pattern": "(", "include_history": True}).status_code == 400


def test_regex_search_history_returns_a_commit_to_open(client: TestClient) -> None:
    body = client.post(
        "/api/git/1/regex-search", json={"pattern": "hostname", "include_history": True}
    ).json()
    assert body["mode"] == "history"
    hit = next(h for h in body["hits"] if h["path"] == "config/router1.cfg")
    old = client.get(
        "/api/git/1/file", params={"path": hit["path"], "ref": hit["commit"]["view_ref"]}
    )
    assert old.status_code == 200


def test_regex_search_history_does_not_hold_the_lease(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = {"inside": False, "log_ran_inside": None}
    real_checkout = browser.git_checkout

    @contextmanager
    def tracking(repository, refresh=True):
        state["inside"] = True
        try:
            with real_checkout(repository, refresh=refresh) as root:
                yield root
        finally:
            state["inside"] = False

    real_log = browser.regex_search.search_history

    def spy(*args, **kwargs):
        state["log_ran_inside"] = state["inside"]
        return real_log(*args, **kwargs)

    monkeypatch.setattr(browser, "git_checkout", tracking)
    monkeypatch.setattr(browser.regex_search, "search_history", spy)
    assert (
        client.post(
            "/api/git/1/regex-search", json={"pattern": "hostname", "include_history": True}
        ).status_code
        == 200
    )
    assert state["log_ran_inside"] is False


def test_regex_search_history_timeout_is_504(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from git import GitCommandError
    from git.cmd import Git

    real = Git.execute

    def execute(self, command, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
        if "log" in command:
            raise GitCommandError(command, -9, stderr="Timeout: the command did not complete")
        return real(self, command, *args, **kwargs)

    monkeypatch.setattr(Git, "execute", execute)
    response = client.post(
        "/api/git/1/regex-search", json={"pattern": "hostname", "include_history": True}
    )
    assert response.status_code == 504


def test_regex_search_busy_runner_is_503(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        browser,
        "_run_regex_job",
        lambda _request: RegexOutcome(ok=False, error="busy", busy=True),
    )
    assert client.post("/api/git/1/regex-search", json={"pattern": "host"}).status_code == 503


def test_regex_search_catastrophic_pattern_blames_only_its_own_file(
    client: TestClient, work: Path
) -> None:
    (work / "evil.txt").write_text("a" * 40 + "!\n")
    (work / "fine.txt").write_text("aaa\n")
    response = client.post(
        "/api/git/1/regex-search", json={"pattern": r"(a+)+$", "file_filter": "*.txt"}
    )
    body = response.json()
    assert response.status_code == 200
    assert body["stopped_files"] == 1
    assert [h["path"] for h in body["hits"]] == ["fine.txt"]

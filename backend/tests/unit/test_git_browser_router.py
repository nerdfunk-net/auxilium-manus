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

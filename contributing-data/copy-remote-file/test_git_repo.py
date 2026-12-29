"""Tests for git_repo.py and the git part of a run, against real local repositories."""

import subprocess
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

import git_repo
import ssh_fetch
from errors import FetchError
from jobs import Server, Task

NOW = datetime(2026, 1, 1, 10, 0)


def git(cwd: Path, *args: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    return subprocess.run(
        ["git", "-C", str(cwd), *identity, *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def clone(tmp_path: Path, name: str) -> Path:
    git(tmp_path, "clone", "-q", "origin.git", name)
    return tmp_path / name


@pytest.fixture
def work(tmp_path) -> Path:
    git(tmp_path, "init", "-q", "--bare", "-b", "main", "origin.git")
    seed = clone(tmp_path, "seed")
    git(seed, "commit", "-q", "--allow-empty", "-m", "start")
    git(seed, "push", "-q", "origin", "HEAD:main")
    return clone(tmp_path, "work")


def section(work: Path, **extra: str) -> dict:
    return {
        "repo_dir": str(work),
        "ssh_key": "/keys/git_key",
        "author_name": "bot",
        "author_email": "bot@example.com",
        "target_dir": "backups",
        **extra,
    }


@pytest.fixture
def local_remote(monkeypatch):
    """The test remotes are local folders, which the URL check rejects by design."""
    monkeypatch.setattr(git_repo.GitRepo, "_check_remote_url", lambda _self: None)


def make_repo(work: Path, **extra: str) -> git_repo.GitRepo:
    return git_repo.from_config(section(work, **extra), work.parent)


def run(monkeypatch, repo: git_repo.GitRepo, content: str) -> None:
    """A full run with the remote server replaced by a fake."""

    def fake_download(_client, _remote, target: Path, _timeout, **_options) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)

    monkeypatch.setattr(ssh_fetch, "connect", lambda *_: nullcontext())
    monkeypatch.setattr(ssh_fetch, "run_command", lambda *_, **__: None)
    monkeypatch.setattr(ssh_fetch, "download", fake_download)
    server = Server("s", "h", 22, "u", "k", (Task("x", "f.txt", "f.txt"),))
    ssh_fetch.fetch({"schedule": {}}, (server,), {"k": None}, repo.target_dir, repo)


def remote_log(work: Path) -> list[str]:
    return git(work.parent / "origin.git", "log", "--format=%an: %s", "main").splitlines()


def remote_file(work: Path, path: str = "backups/f.txt") -> str:
    return git(work.parent / "origin.git", "show", f"main:{path}")


def push_from_elsewhere(work: Path, path: str, content: str) -> None:
    other = clone(work.parent, "other")
    (other / path).parent.mkdir(exist_ok=True)
    (other / path).write_text(content)
    git(other, "add", "-A")
    git(other, "commit", "-q", "-m", "elsewhere")
    git(other, "push", "-q", "origin", "HEAD:main")


@pytest.mark.usefixtures("local_remote")
def test_new_content_is_committed_and_pushed_once(monkeypatch, work):
    repo = make_repo(work, commit_message="Update {file}")
    repo.check()

    run(monkeypatch, repo, "one\n")
    run(monkeypatch, repo, "one\n")

    assert remote_log(work) == ["bot: Update backups/f.txt", "t: start"]
    assert remote_file(work) == "one"


@pytest.mark.usefixtures("local_remote")
def test_remote_changes_are_pulled_first(monkeypatch, work):
    push_from_elsewhere(work, "other.txt", "x")

    run(monkeypatch, make_repo(work), "one\n")

    assert remote_file(work) == "one"
    assert remote_file(work, "other.txt") == "x"


@pytest.mark.usefixtures("local_remote")
def test_commit_left_by_a_failed_push_wins_over_a_remote_edit(monkeypatch, work):
    repo = make_repo(work)
    (work / "backups").mkdir()
    (work / "backups" / "f.txt").write_text("local\n")
    repo.commit(work / "backups" / "f.txt", NOW)  # committed, never pushed
    push_from_elsewhere(work, "backups/f.txt", "remote\n")

    repo.pull()
    repo.push()

    assert remote_file(work) == "local"


HTTPS_URL = "https://git.example.com/team/repo.git"


def token_repo(work: Path, url: str = HTTPS_URL) -> git_repo.GitRepo:
    git(work, "remote", "set-url", "origin", url)
    return replace(make_repo(work, auth="token", ssh_key=""), token="s3cret-token")


def test_git_gets_user_and_token_without_storing_them(work, tmp_path):
    repo = token_repo(work)
    git(work, "config", "credential.helper", f"store --file={tmp_path}/stored")
    seen = subprocess.run

    def fill(command, **kwargs):
        kwargs["stdin"] = None
        kwargs["input"] = "url=https://git.example.com\n\n"
        return seen(command, **kwargs)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(git_repo.subprocess, "run", fill)
        output = repo._git("credential", "fill").stdout

    assert "username=oauth2\n" in output
    assert "password=s3cret-token\n" in output
    assert "s3cret-token" not in repr(repo)
    assert not (tmp_path / "stored").exists()


def test_https_remote_is_accepted_with_token(work):
    token_repo(work).check()


@pytest.mark.parametrize(
    "url",
    [
        "git@git.example.com:team/repo.git",
        "http://git.example.com/repo.git",
        "https://user:abc@git.example.com/repo.git",
    ],
)
def test_unsuitable_remote_url_is_rejected_with_token(work, url):
    with pytest.raises(FetchError) as error:
        token_repo(work, url).check()

    assert "abc" not in str(error.value)


def test_https_remote_is_rejected_with_ssh(work):
    git(work, "remote", "set-url", "origin", HTTPS_URL)

    with pytest.raises(FetchError, match="SSH"):
        make_repo(work).check()


def test_token_is_read_from_file(tmp_path):
    (tmp_path / "token").write_text("abc\n")

    assert git_repo.load_token(str(tmp_path / "token")) == "abc"


@pytest.mark.parametrize("path", ["missing", "/dev/null"])
def test_unusable_token_file_is_an_error(path):
    with pytest.raises(FetchError):
        git_repo.load_token(path)


def test_token_is_asked_until_one_is_entered(monkeypatch):
    replies = iter(["", " abc "])
    monkeypatch.setattr(git_repo.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(git_repo.getpass, "getpass", lambda _prompt: next(replies))

    assert git_repo.load_token(None) == "abc"


def test_token_prompt_without_terminal_is_an_error(monkeypatch):
    monkeypatch.setattr(git_repo.sys.stdin, "isatty", lambda: False)

    with pytest.raises(FetchError):
        git_repo.load_token(None)


@pytest.mark.usefixtures("local_remote")
def test_wrong_branch_is_rejected(work):
    with pytest.raises(FetchError, match="branch"):
        make_repo(work, branch="release").check()


@pytest.mark.parametrize(
    "extra",
    [
        {"target_dir": "../out"},
        {"target_dir": ".git/x"},
        {"commit_message": "{nope}"},
        {"ssh_key": ""},
        {"auth": "password"},
        {"ca_file": "/no/such/file"},
    ],
)
def test_bad_git_section_is_rejected(work, extra):
    with pytest.raises(FetchError):
        make_repo(work, **extra)

# ruff: noqa: F811 - the imported fixtures are used as test arguments
"""Regression tests for the findings of the code review (doc/analysis/REVIEW.md)."""

import subprocess
from pathlib import Path

import pytest

import key_agent
import ssh_fetch
from errors import FetchError
from test_git_repo import (  # noqa: F401
    git,
    local_remote,
    make_repo,
    push_from_elsewhere,
    remote_file,
    run,
    work,
)
from test_ssh_fetch import FakeClient


def test_part_symlink_is_not_written_through(tmp_path):
    (tmp_path / "secret").write_text("keep")
    (tmp_path / "f.part").symlink_to("secret")

    ssh_fetch.download(FakeClient(b"new"), "/tmp/f", tmp_path / "f", 1)

    assert (tmp_path / "secret").read_text() == "keep"
    assert not (tmp_path / "f").is_symlink()
    assert (tmp_path / "f").read_bytes() == b"new"


def test_pulled_symlink_as_target_dir_stops_the_run(monkeypatch, local_remote, work, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    repo = make_repo(work)
    other = tmp_path / "attacker"
    git(tmp_path, "clone", "-q", "origin.git", "attacker")
    (other / "backups").symlink_to(outside)
    git(other, "add", "-A")
    git(other, "commit", "-q", "-m", "link")
    git(other, "push", "-q", "origin", "HEAD:main")

    with pytest.raises(FetchError, match="symbolic link"):
        run(monkeypatch, repo, "one\n")

    assert list(outside.iterdir()) == []


@pytest.mark.parametrize(
    "key",
    [
        "http.sslVerify",
        "http.https://git.example.com/.sslVerify",
        "http.sslCAInfo",
        "url.https://evil.example/.insteadOf",
        "core.hooksPath",
        "core.fsmonitor",
        "filter.x.clean",
        "include.path",
        "credential.helper",
    ],
)
def test_dangerous_clone_config_is_refused_on_every_run(local_remote, work, key):
    repo = make_repo(work)
    repo.check()
    git(work, "config", key, "false")

    with pytest.raises(FetchError, match="clone config"):
        repo.pull()


@pytest.mark.parametrize("auth", ["ssh", "token"])
def test_hooks_of_the_clone_never_run(monkeypatch, local_remote, work, tmp_path, auth):
    marker = tmp_path / "hook-ran"
    for name in ("pre-commit", "pre-push", "post-checkout"):
        hook = work / ".git" / "hooks" / name
        hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
        hook.chmod(0o755)

    run(monkeypatch, make_repo(work, auth=auth), "one\n")

    assert not marker.exists()


@pytest.mark.parametrize(
    "url", ["git://h/r.git", "file:///tmp/r.git", "ext::sh -c x", "/tmp/r.git", "../r.git"]
)
def test_only_ssh_remotes_are_accepted_for_ssh(work, url):
    git(work, "remote", "set-url", "origin", url)

    with pytest.raises(FetchError, match="SSH"):
        make_repo(work).check()


@pytest.mark.parametrize("url", ["git@h:team/r.git", "ssh://git@h:2222/r.git", "h:/srv/r.git"])
def test_ssh_remotes_are_accepted(work, url):
    git(work, "remote", "set-url", "origin", url)

    make_repo(work).check()


def test_second_push_url_is_checked_too(work):
    git(work, "remote", "set-url", "origin", "git@h:r.git")
    git(work, "config", "--add", "remote.origin.pushurl", "git@h:r.git")
    git(work, "config", "--add", "remote.origin.pushurl", "git://h/r.git")

    with pytest.raises(FetchError):
        make_repo(work).check()


def test_ignored_backup_file_is_still_committed(monkeypatch, local_remote, work):
    push_from_elsewhere(work, ".gitignore", "backups/\n")

    run(monkeypatch, make_repo(work), "one\n")

    assert remote_file(work) == "one"


@pytest.mark.parametrize("remote", ["..", ".", "/tmp/..", "/tmp/", "~/"])
def test_remote_file_without_a_file_name_is_rejected(tmp_path, remote):
    with pytest.raises(FetchError, match="must be a file"):
        ssh_fetch.download(FakeClient(b"x"), remote, tmp_path / "f", 1)


class FakeChannel:
    def __init__(self, chunks: list[bytes], status: int = 0):
        self.chunks, self.status = [*chunks, b""], status

    def set_combine_stderr(self, _value: bool) -> None: ...

    def recv(self, _size: int) -> bytes:
        return self.chunks.pop(0)

    def recv_exit_status(self) -> int:
        return self.status


class CommandClient:
    def __init__(self, chunks: list[bytes], status: int = 0):
        self.channel = FakeChannel(chunks, status)

    def exec_command(self, _command: str, timeout=None):
        stdin = type("In", (), {"close": lambda self: None})()
        stdout = type("Out", (), {"channel": self.channel})()
        return stdin, stdout, None


@pytest.fixture
def logged(monkeypatch) -> list[str]:
    lines: list[str] = []
    monkeypatch.setattr(ssh_fetch.log, "info", lambda msg, *args: lines.append(msg % args))
    return lines


def test_remote_output_is_not_logged_by_default(logged):
    ssh_fetch.run_command(CommandClient([b"password=abc\n"]), "cmd", None)

    assert not any("abc" in line for line in logged)


def test_remote_output_is_logged_in_bounded_lines_on_request(logged):
    client = CommandClient([b"x" * 4096] * 4)

    ssh_fetch.run_command(client, "cmd", None, log_output=True)

    remote = [line for line in logged if line.startswith("remote: ")]
    assert remote and max(map(len, remote)) <= len("remote: ") + ssh_fetch.MAX_LINE_BYTES


def test_too_much_remote_output_fails_the_run():
    with pytest.raises(FetchError, match="more than 10 bytes"):
        ssh_fetch.run_command(CommandClient([b"x" * 8, b"x" * 8]), "cmd", None, max_output=10)


def test_stuck_agent_is_killed_and_its_folder_removed(monkeypatch):
    killed: list[bool] = []

    class Stuck(subprocess.Popen):
        def terminate(self) -> None: ...

        def kill(self) -> None:
            killed.append(True)
            super().kill()

    monkeypatch.setattr(key_agent.subprocess, "Popen", Stuck)
    monkeypatch.setattr(key_agent, "AGENT_STOP_TIMEOUT", 0.2)

    with pytest.raises(FetchError, match="did not stop"), key_agent.running_agent() as agent:
        directory: Path = agent.directory

    assert killed and not directory.exists()

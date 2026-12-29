# ruff: noqa: F811 - the imported fixtures are used as test arguments
"""Tests for the servers and tasks of config.toml and the loop over them."""

from contextlib import nullcontext
from pathlib import Path

import pytest

import ssh_fetch
from errors import FetchError
from jobs import Server, Task, parse_servers
from test_git_repo import (  # noqa: F401
    local_remote,
    make_repo,
    remote_file,
    remote_log,
    work,
)
from transfer import open_parent

TASK = {"command": "c", "remote_file": "/tmp/f.txt"}


def server(name: str = "web01", **extra) -> dict:
    return {"name": name, "host": "h", "user": "u", **extra}


def config(*servers: dict, tasks: list[dict] | None = None, key: str = "/keys/k") -> dict:
    return {
        "ssh": {"private_key": key},
        "server": list(servers),
        "task": [TASK] if tasks is None else tasks,
    }


def test_shared_key_and_task_and_default_destination():
    first, second = parse_servers(config(server("a"), server("b", private_key="/keys/b", port=2)))

    assert (first.private_key, first.port, first.tasks[0].local_file) == ("/keys/k", 22, "a/f.txt")
    assert (second.private_key, second.port, second.tasks[0].local_file) == ("/keys/b", 2, "b/f.txt")


def test_own_tasks_replace_the_shared_ones():
    own = {"command": "o", "remote_file": "x", "local_file": "./all//{server}.cfg"}

    (parsed,) = parse_servers(config(server(task=[own])))

    assert [(t.command, t.local_file) for t in parsed.tasks] == [("o", "all/web01.cfg")]


@pytest.mark.parametrize(
    "path", ["/etc/x", "~/x", "../x", "a/../../x", ".git/config", "a/.GIT/x", "dir/", ".", "{host}"]
)
def test_unsafe_destination_is_rejected(path):
    with pytest.raises(FetchError, match="local_file"):
        parse_servers(config(server(), tasks=[{**TASK, "local_file": path}]))


@pytest.mark.parametrize(
    ("cfg", "message"),
    [
        (config(server("a"), server("a")), "unique"),
        (config(server("a"), server("b"), tasks=[{**TASK, "local_file": "x"}]), "same file"),
        (
            config(server(), tasks=[{**TASK, "local_file": "x"}, {**TASK, "local_file": "x/y"}]),
            "file and as a folder",
        ),
        (config(server("../a")), "name may only"),
        (config(server(), key=""), "private_key"),
        (config(server(), tasks=[]), "At least one"),
        ({**config(server()), "server": {"host": "h"}}, "old format"),
        ({**config(server()), "task": TASK}, "old format"),
        ({"server": [server(private_key="k")]}, "no task"),
        (config({"name": "a", "user": "u"}), "host"),
    ],
)
def test_bad_configuration_is_rejected(cfg, message):
    with pytest.raises(FetchError, match=message):
        parse_servers(cfg)


def test_link_below_the_target_folder_is_not_followed(tmp_path):
    (tmp_path / "outside").mkdir()
    (tmp_path / "root").mkdir()
    (tmp_path / "root" / "link").symlink_to(tmp_path / "outside")

    target = tmp_path / "root" / "link" / "sub" / "f"
    with pytest.raises(FetchError, match="symbolic link"), open_parent(tmp_path / "root", target):
        pass

    assert list((tmp_path / "outside").iterdir()) == []


def fake_remote(monkeypatch, unreachable: str = "", missing: str = "") -> None:
    def connect(_cfg, target: Server, _key):
        if target.name == unreachable:
            raise OSError("no route")
        return nullcontext(target.name)

    def download(client, remote: str, target: Path, _timeout, **_options) -> None:
        if remote == missing:
            raise FetchError("not found")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"{client.enter_result}:{remote}\n")

    monkeypatch.setattr(ssh_fetch, "connect", connect)
    monkeypatch.setattr(ssh_fetch, "run_command", lambda *_, **__: None)
    monkeypatch.setattr(ssh_fetch, "download", download)


def two_servers() -> tuple[Server, ...]:
    return tuple(
        Server(n, "h", 22, "u", "k", tuple(Task("c", f, f"{n}/{f}") for f in ("one", "two")))
        for n in ("a", "b")
    )


@pytest.mark.usefixtures("local_remote")
def test_one_commit_per_file_and_one_push(monkeypatch, work):
    repo = make_repo(work, commit_message="{server} {file}")
    pushes = []
    push = type(repo).push
    monkeypatch.setattr(type(repo), "push", lambda self: pushes.append(push(self)))
    fake_remote(monkeypatch)

    assert ssh_fetch.run_job({"schedule": {}}, two_servers(), {"k": None}, repo.target_dir, repo)

    assert len(pushes) == 1
    assert remote_log(work)[:4] == [
        "bot: b backups/b/two",
        "bot: b backups/b/one",
        "bot: a backups/a/two",
        "bot: a backups/a/one",
    ]
    assert remote_file(work, "backups/b/two") == "b:two"


@pytest.mark.parametrize(
    ("fault", "written"),
    [({"unreachable": "a"}, ["b/one", "b/two"]), ({"missing": "one"}, ["a/two", "b/two"])],
)
def test_a_failure_does_not_stop_the_others(monkeypatch, tmp_path, fault, written):
    fake_remote(monkeypatch, **fault)

    assert not ssh_fetch.run_job({"schedule": {}}, two_servers(), {"k": None}, tmp_path)

    assert sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*") if p.is_file()) == written

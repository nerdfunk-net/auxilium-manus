# ruff: noqa: F811 - the imported fixtures are used as test arguments
"""Regression tests for the review of the multi-server change (doc/analysis/REVIEW.md)."""

import pytest

import ssh_fetch
from errors import FetchError
from jobs import parse_servers
from test_git_repo import NOW, local_remote, make_repo, work  # noqa: F401
from test_hardening import CommandClient, logged  # noqa: F401
from test_jobs import TASK, config, server
from test_ssh_fetch import FakeClient


@pytest.mark.parametrize("name", [".git", ".GIT"])
def test_default_destination_may_not_be_git_metadata(name):
    with pytest.raises(FetchError, match="relative path"):
        parse_servers(config(server(), tasks=[{**TASK, "remote_file": f"/var/{name}"}]))


def test_file_that_git_does_not_take_is_an_error(work):
    (work / "backups" / "x").mkdir(parents=True)
    (work / "backups" / "x" / ".git").write_text("content")

    with pytest.raises(FetchError, match="git did not add"):
        make_repo(work).commit(work / "backups" / "x" / ".git", NOW)


@pytest.mark.parametrize(
    "cfg",
    [
        config(server("web01"), server("Web01")),
        config(server(), tasks=[{**TASK, "local_file": f} for f in ("A.txt", "a.txt")]),
        config(server(), tasks=[{**TASK, "local_file": f} for f in ("Foo", "foo/bar")]),
        # The same letter, composed and decomposed
        config(server(), tasks=[{**TASK, "local_file": f} for f in ("\u00e9", "e\u0301")]),
    ],
)
def test_names_that_differ_only_in_case_or_form_collide(cfg):
    with pytest.raises(FetchError, match="unique|same file|as a folder"):
        parse_servers(cfg)


@pytest.mark.parametrize("key", ["remote_file", "local_file"])
@pytest.mark.parametrize("char", ["\n", "\0", "\x1b", "\x7f"])
def test_control_characters_are_rejected(key, char):
    with pytest.raises(FetchError, match="control character"):
        parse_servers(config(server(), tasks=[{**TASK, key: f"/tmp/a{char}b"}]))


@pytest.mark.parametrize(
    ("where", "key", "value"),
    [
        ("server", "port", "22"),
        ("server", "port", 0),
        ("server", "port", 99999),
        ("server", "port", True),
        ("task", "command_timeout", "600"),
        ("task", "command_timeout", -1),
        ("task", "max_output_bytes", "10"),
        ("task", "max_output_bytes", 0),
        ("task", "max_download_bytes", 1.5),
        ("ssh", "connect_timeout", "15"),
        ("ssh", "transfer_timeout", 0),
    ],
)
def test_wrong_numbers_fail_at_startup(where, key, value):
    cfg = config(server())
    target = {"server": cfg["server"][0], "task": dict(TASK), "ssh": cfg["ssh"]}[where]
    target[key] = value
    if where == "task":
        cfg["task"] = [target]

    with pytest.raises(FetchError, match=key):
        parse_servers(cfg)


@pytest.mark.parametrize("announced", [True, False])
def test_too_large_download_keeps_the_old_file(tmp_path, announced):
    (tmp_path / "f").write_bytes(b"old")
    client = FakeClient(b"x" * 11)
    if not announced:
        client.sftp.size = 0  # e.g. a device or a file that grows

    with pytest.raises(FetchError, match="more than 10 bytes"):
        ssh_fetch.download(client, "/tmp/f", tmp_path / "f", 1, max_bytes=10)

    assert [p.name for p in tmp_path.iterdir()] == ["f"]
    assert (tmp_path / "f").read_bytes() == b"old"


def test_folder_swapped_for_a_link_during_the_copy_is_not_followed(tmp_path):
    outside, root = tmp_path / "outside", tmp_path / "root"
    outside.mkdir()
    client = FakeClient(b"new")
    write = client.sftp.getfo

    def swap(*args, **kwargs):
        (root / "sub").rename(root / "moved")
        (root / "sub").symlink_to(outside)
        write(*args, **kwargs)

    client.sftp.getfo = swap

    ssh_fetch.download(client, "/tmp/f", root / "sub" / "f", 1, root=root)

    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("log_output", [False, True])
def test_command_is_only_logged_with_log_output(logged, log_output):
    ssh_fetch.run_command(CommandClient([]), "PASSWORD=abc dump", None, log_output=log_output)

    assert any("abc" in line for line in logged) is log_output

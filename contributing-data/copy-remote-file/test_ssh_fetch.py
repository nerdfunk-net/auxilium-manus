"""Tests for ssh_fetch.py. Run with: python -m pytest test_ssh_fetch.py"""

import subprocess
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import paramiko
import pytest

import key_agent
import ssh_fetch

BERLIN = ZoneInfo("Europe/Berlin")


def write_config(tmp_path: Path, schedule: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(
        '[[server]]\nname = "s"\nhost = "h"\nuser = "u"\n'
        '[ssh]\nprivate_key = "/keys/k"\n'
        '[[task]]\ncommand = "true"\nremote_file = "/tmp/f"\n'
        '[output]\nlocal_dir = "out"\n'
        f"{schedule}\n"
    )
    return path


def test_valid_schedule_is_accepted(tmp_path):
    path = write_config(tmp_path, '[schedule]\ncron = "*/15 * * * *"\ntimezone = "Europe/Berlin"')

    cfg = ssh_fetch.load_config(path)

    assert ssh_fetch.get_timezone(cfg) == BERLIN


@pytest.mark.parametrize(
    "schedule",
    [
        "",
        '[schedule]\ncron = "nonsense"',
        '[schedule]\ncron = "* * * * * *"',
        "[schedule]\ncron = 15",
        '[schedule]\ncron = "0 0 30 2 *"',
        '[schedule]\ncron = "* * * * *"\ntimezone = "Mars/Base"',
    ],
)
def test_invalid_schedule_is_rejected(tmp_path, schedule):
    with pytest.raises(ssh_fetch.FetchError):
        ssh_fetch.load_config(write_config(tmp_path, schedule))


def test_next_run_is_the_next_cron_time():
    now = datetime(2026, 1, 1, 10, 7, tzinfo=BERLIN)

    assert ssh_fetch.next_run("*/15 * * * *", now) == datetime(2026, 1, 1, 10, 15, tzinfo=BERLIN)


class Clock:
    def __init__(self, start: datetime):
        self.now = start

    def __call__(self, tz) -> datetime:
        return self.now.astimezone(tz)

    def sleep(self, seconds: float) -> None:
        self.now = datetime.fromtimestamp(self.now.timestamp() + seconds, BERLIN)


class Stop(Exception):
    pass


def run_schedule(job_durations: list[int]) -> list[str]:
    """Runs the loop with a fake clock and returns the start time of every run."""
    clock = Clock(datetime(2026, 1, 1, 10, 7, tzinfo=BERLIN))
    starts: list[str] = []

    def job() -> None:
        if len(starts) == len(job_durations):
            raise Stop
        starts.append(clock.now.strftime("%H:%M"))
        clock.sleep(job_durations[len(starts) - 1])

    with pytest.raises(Stop):
        ssh_fetch.run_forever(job, "*/15 * * * *", BERLIN, now=clock, sleep=clock.sleep)
    return starts


def test_runs_at_once_and_then_on_schedule():
    assert run_schedule([1, 1, 1]) == ["10:07", "10:15", "10:30"]


def test_times_missed_during_a_long_run_are_skipped():
    assert run_schedule([1, 40 * 60, 1]) == ["10:07", "10:15", "11:00"]


@pytest.mark.parametrize(
    "error", [ssh_fetch.FetchError("x"), paramiko.SSHException("x"), OSError("x"), EOFError()]
)
def test_failed_run_does_not_raise(monkeypatch, error):
    def fail(*_args):
        raise error

    monkeypatch.setattr(ssh_fetch, "fetch", fail)

    assert ssh_fetch.run_job({}, (), {}, Path(".")) is False


class FakeSftp:
    def __init__(self, content: bytes, fail: bool):
        self.content, self.fail = content, fail
        self.size = len(content)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def get_channel(self):
        return type("Channel", (), {"settimeout": lambda self, _t: None})()

    def stat(self, _remote: str):
        return type("Attributes", (), {"st_size": self.size})()

    def getfo(self, _remote: str, local, **_options) -> None:
        local.write(self.content)
        if self.fail:
            raise OSError("connection lost")


class FakeClient:
    def __init__(self, content: bytes, fail: bool = False):
        self.sftp = FakeSftp(content, fail)

    def open_sftp(self):
        return self.sftp


def test_download_overwrites_the_old_file(tmp_path):
    (tmp_path / "f").write_bytes(b"old")

    ssh_fetch.download(FakeClient(b"new"), "/tmp/f", tmp_path / "f", 1)

    assert (tmp_path / "f").read_bytes() == b"new"


def test_failed_download_keeps_the_old_file(tmp_path):
    (tmp_path / "f").write_bytes(b"old")

    with pytest.raises(ssh_fetch.FetchError):
        ssh_fetch.download(FakeClient(b"par", fail=True), "/tmp/f", tmp_path / "f", 1)

    assert (tmp_path / "f").read_bytes() == b"old"
    assert not (tmp_path / "f.part").exists()


def make_key(path: Path, passphrase: str = "") -> Path:
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", passphrase, "-f", str(path)], check=True
    )
    return path


def answer_prompts(monkeypatch, answers: list[str]) -> None:
    replies = iter(answers)
    monkeypatch.setattr(key_agent.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(key_agent.getpass, "getpass", lambda _prompt: next(replies))


@pytest.fixture
def agent():
    with key_agent.running_agent() as running:
        yield running


def test_key_is_unlocked_and_empty_input_is_not_counted(monkeypatch, tmp_path, agent):
    key = make_key(tmp_path / "key", "secret-pass")
    answer_prompts(monkeypatch, ["", "", "", "", "bad", "secret-pass"])

    public = agent.unlock(key, "server")

    assert public.read_text().split()[1] == (tmp_path / "key.pub").read_text().split()[1]
    assert agent.agent_key(public).get_name() == "ssh-ed25519"


def test_shared_passphrase_is_asked_only_once(monkeypatch, tmp_path, agent):
    first = make_key(tmp_path / "a", "secret-pass")
    second = make_key(tmp_path / "b", "secret-pass")
    answer_prompts(monkeypatch, ["secret-pass"])  # a second prompt would raise StopIteration

    pubs = [agent.unlock(first, "server"), agent.unlock(second, "git")]

    blobs = [agent.agent_key(pub).get_base64() for pub in pubs]
    assert blobs[0] != blobs[1]


def test_key_without_passphrase_needs_no_terminal(monkeypatch, tmp_path, agent):
    monkeypatch.setattr(key_agent.sys.stdin, "isatty", lambda: False)

    assert agent.unlock(make_key(tmp_path / "key"), "server").is_file()


def test_three_wrong_passphrases_give_up(monkeypatch, tmp_path, agent):
    key = make_key(tmp_path / "key", "secret-pass")
    answer_prompts(monkeypatch, ["a", "b", "c"])

    with pytest.raises(ssh_fetch.FetchError):
        agent.unlock(key, "server")


def test_encrypted_key_without_terminal_is_an_error(monkeypatch, tmp_path, agent):
    key = make_key(tmp_path / "key", "secret-pass")
    monkeypatch.setattr(key_agent.sys.stdin, "isatty", lambda: False)

    with pytest.raises(ssh_fetch.FetchError):
        agent.unlock(key, "server")

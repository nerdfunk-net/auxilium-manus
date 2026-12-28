#!/usr/bin/env python3
"""Daemon: runs a command on a server over SSH and copies a file, on a cron schedule.

With a [git] section the file is copied into an existing clone, committed and pushed.

Usage:    ./ssh_fetch.py [-c config.toml]
Requires: Python >= 3.11, paramiko, croniter, OpenSSH client tools; git for [git]

The SSH keys are unlocked once at startup and held by a private ssh-agent.
"""

import argparse
import logging
import os
import posixpath
import signal
import sys
import tempfile
import time
import tomllib
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import paramiko
from croniter import CroniterError, croniter

import git_repo
from errors import FetchError
from git_repo import GitRepo
from key_agent import KeyAgent, running_agent

# Longest single sleep, so that a corrected system clock is noticed soon
MAX_SLEEP_SECONDS = 60
KEEPALIVE_SECONDS = 30
# A download that receives nothing for this long is aborted
DEFAULT_TRANSFER_TIMEOUT = 300
# A command that prints more than this fails the run
DEFAULT_MAX_OUTPUT_BYTES = 10 * 1024 * 1024
# Longer lines of remote output are split in the log
MAX_LINE_BYTES = 4096

log = logging.getLogger("ssh_fetch")


class Shutdown(BaseException):
    """Raised by the signal handler; not an Exception, so a run cannot swallow it."""


def load_config(path: Path) -> dict:
    try:
        with path.open("rb") as fh:
            cfg = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise FetchError(f"Cannot read configuration {path}: {exc}") from exc

    required = {
        "server": ("host", "user"),
        "ssh": ("private_key",),
        "task": ("command", "remote_file") if "git" in cfg else ("command", "remote_file", "local_dir"),
        "schedule": ("cron",),
    }
    missing = [
        f"[{section}] {key}"
        for section, keys in required.items()
        for key in keys
        if not cfg.get(section, {}).get(key)
    ]
    if missing:
        raise FetchError("Missing configuration entries: " + ", ".join(missing))
    remote_name(cfg["task"]["remote_file"])
    validate_schedule(cfg)
    return cfg


def get_timezone(cfg: dict) -> ZoneInfo:
    name = cfg["schedule"].get("timezone", "UTC")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError) as exc:
        raise FetchError(f"Unknown [schedule] timezone: {name!r}") from exc


def validate_schedule(cfg: dict) -> None:
    cron = cfg["schedule"]["cron"]
    if not isinstance(cron, str) or len(cron.split()) != 5 or not croniter.is_valid(cron):
        raise FetchError(f"Invalid [schedule] cron (five fields expected): {cron!r}")
    try:
        next_run(cron, datetime.now(get_timezone(cfg)))
    except CroniterError as exc:
        raise FetchError(f"[schedule] cron never matches a date: {cron!r}") from exc


def next_run(cron: str, after: datetime) -> datetime:
    return croniter(cron, after).get_next(datetime)


def known_hosts_path(cfg: dict) -> Path:
    return Path(cfg["ssh"].get("known_hosts", "~/.ssh/known_hosts")).expanduser()


def connect(cfg: dict, key: paramiko.PKey) -> paramiko.SSHClient:
    server, ssh = cfg["server"], cfg["ssh"]
    client = paramiko.SSHClient()
    client.load_host_keys(str(known_hosts_path(cfg)))
    # Unknown servers are rejected (protection against man-in-the-middle)
    client.set_missing_host_key_policy(paramiko.RejectPolicy())
    try:
        client.connect(
            hostname=server["host"],
            port=server.get("port", 22),
            username=server["user"],
            pkey=key,
            timeout=ssh.get("connect_timeout", 15),
            allow_agent=False,
            look_for_keys=False,
        )
    except BaseException:
        client.close()
        raise
    if transport := client.get_transport():
        transport.set_keepalive(KEEPALIVE_SECONDS)
    return client


def log_lines(data: bytes) -> None:
    for start in range(0, len(data), MAX_LINE_BYTES):
        log.info("remote: %s", data[start : start + MAX_LINE_BYTES].decode(errors="replace"))


def run_command(
    client: paramiko.SSHClient,
    command: str,
    timeout: float | None,
    *,
    log_output: bool = False,
    max_output: int = DEFAULT_MAX_OUTPUT_BYTES,
) -> None:
    """Runs the command. Its output may hold secrets, so it is only logged on request."""
    log.info("Running: %s", command)
    stdin, stdout, _ = client.exec_command(command, timeout=timeout)
    stdin.close()
    stdout.channel.set_combine_stderr(True)
    pending = b""
    received = 0
    for chunk in iter(lambda: stdout.channel.recv(4096), b""):
        received += len(chunk)
        if received > max_output:
            raise FetchError(f"The command printed more than {max_output} bytes, nothing is copied.")
        if not log_output:
            continue
        *lines, pending = (pending + chunk).split(b"\n")
        for line in lines:
            log_lines(line)
        if len(pending) >= MAX_LINE_BYTES:
            log_lines(pending)
            pending = b""
    log_lines(pending)
    status = stdout.channel.recv_exit_status()
    if status != 0:
        hint = "" if log_output else " Set [task] log_output = true to see its output."
        raise FetchError(f"Command failed (exit code {status}), nothing is copied.{hint}")


def remote_name(remote_file: str) -> str:
    """The file name of remote_file; rejects paths that do not name a file."""
    name = posixpath.basename(remote_file.removeprefix("~/"))
    if name in ("", ".", ".."):
        raise FetchError(f"remote_file must be a file, not a directory: {remote_file!r}")
    return name


def download(
    client: paramiko.SSHClient, remote_file: str, local_dir: Path, timeout: float
) -> Path:
    name = remote_name(remote_file)
    # SFTP has no shell: "~/" is resolved relative to the home directory
    remote_file = remote_file.removeprefix("~/")

    local_dir.mkdir(parents=True, exist_ok=True)
    target = local_dir / name

    with client.open_sftp() as sftp:
        if channel := sftp.get_channel():
            channel.settimeout(timeout)
        # A new file with a random name: nothing that exists, e.g. a link, is written through
        handle, partial_name = tempfile.mkstemp(dir=local_dir, prefix=f".{name}.", suffix=".part")
        partial = Path(partial_name)
        try:
            with os.fdopen(handle, "wb") as fh:
                os.fchmod(fh.fileno(), 0o644)
                sftp.getfo(remote_file, fh)
            partial.replace(target)  # replace only after a complete download
        except OSError as exc:
            raise FetchError(f"Copying {remote_file} failed: {exc}") from exc
        finally:
            partial.unlink(missing_ok=True)
    return target


def fetch(
    cfg: dict, key: paramiko.PKey, local_dir: Path, repo: GitRepo | None = None
) -> Path:
    """One run: with a repository it is pull, copy, commit, push."""
    task = cfg["task"]
    timeout = cfg["ssh"].get("transfer_timeout", DEFAULT_TRANSFER_TIMEOUT)
    if repo:
        repo.pull()
        repo.prepare_target_dir()
    with connect(cfg, key) as client:
        run_command(
            client,
            task["command"],
            task.get("command_timeout") or None,
            log_output=task.get("log_output") is True,
            max_output=task.get("max_output_bytes", DEFAULT_MAX_OUTPUT_BYTES),
        )
        target = download(client, task["remote_file"], local_dir, timeout)
    if repo:
        repo.commit(target, datetime.now(get_timezone(cfg)))
        repo.push()
    return target


def run_job(
    cfg: dict, key: paramiko.PKey, local_dir: Path, repo: GitRepo | None = None
) -> bool:
    """One run. A failure is logged and never stops the daemon."""
    try:
        target = fetch(cfg, key, local_dir, repo)
    except FetchError as exc:
        log.error("Run failed: %s", exc)
    except (paramiko.SSHException, OSError, EOFError) as exc:
        log.error("Run failed, SSH/network error: %s", exc or type(exc).__name__)
    except Exception:
        log.exception("Run failed with an unexpected error")
    else:
        log.info("Done: %s", target)
        return True
    return False


def run_forever(
    job: Callable[[], object],
    cron: str,
    tz: tzinfo,
    *,
    now: Callable[[tzinfo], datetime] = datetime.now,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Runs the job at once, then at every cron time.

    The next time is computed after a run has finished, so runs never overlap and
    times missed during a long run are skipped.
    """
    while True:
        job()
        due = next_run(cron, now(tz))
        log.info("Next run: %s", due.isoformat(timespec="minutes"))
        while (remaining := due.timestamp() - now(tz).timestamp()) > 0:
            sleep(min(remaining, MAX_SLEEP_SECONDS))


def setup_logging(tz: tzinfo) -> None:
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    formatter.converter = lambda stamp: datetime.fromtimestamp(stamp or 0, tz).timetuple()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    log.addHandler(handler)
    log.setLevel(logging.INFO)


def raise_shutdown(signum: int, _frame: object) -> None:
    raise Shutdown(signal.Signals(signum).name)


def prepare(
    config_path: Path, agent: KeyAgent
) -> tuple[dict, paramiko.PKey, Path, GitRepo | None]:
    """Everything that must work before the daemon starts."""
    cfg = load_config(config_path)
    config_dir = config_path.resolve().parent
    if not known_hosts_path(cfg).is_file():
        raise FetchError(f"known_hosts file not found: {known_hosts_path(cfg)}")

    repo = git_repo.from_config(cfg["git"], config_dir) if "git" in cfg else None
    if repo:
        repo.check()
        repo.prepare_target_dir()
        local_dir = repo.target_dir
    else:
        local_dir = Path(cfg["task"]["local_dir"]).expanduser()
        if not local_dir.is_absolute():
            local_dir = config_dir / local_dir
        local_dir.mkdir(parents=True, exist_ok=True)
    if not os.access(local_dir, os.W_OK):
        raise FetchError(f"Download folder is not writable by user ID {os.getuid()}: {local_dir}")

    server_pub = agent.unlock(Path(cfg["ssh"]["private_key"]).expanduser(), "server")
    if repo and repo.auth == "ssh":
        git_pub = agent.unlock(Path(cfg["git"]["ssh_key"]).expanduser(), "git")
        command = git_repo.ssh_command(git_pub, known_hosts_path(cfg).resolve())
        repo = replace(repo, ssh_command=command)
    elif repo:
        repo = replace(repo, token=git_repo.load_token(cfg["git"].get("token_file")))
    return cfg, agent.agent_key(server_pub), local_dir, repo


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a command over SSH and fetch a file on a schedule.")
    parser.add_argument(
        "-c", "--config", type=Path,
        default=Path(__file__).with_name("config.toml"),
        help="path of the configuration file (default: config.toml next to the script)",
    )
    args = parser.parse_args()

    # From the start, so that the agent is stopped even while waiting for a passphrase
    signal.signal(signal.SIGTERM, raise_shutdown)
    signal.signal(signal.SIGINT, raise_shutdown)
    try:
        with running_agent() as agent:
            cfg, key, local_dir, repo = prepare(args.config, agent)
            tz = get_timezone(cfg)
            setup_logging(tz)
            log.info("Keys unlocked, schedule: %s (%s)", cfg["schedule"]["cron"], tz)
            run_forever(lambda: run_job(cfg, key, local_dir, repo), cfg["schedule"]["cron"], tz)
    except (FetchError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except Shutdown as exc:
        log.info("Stopping (%s)", exc)
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())

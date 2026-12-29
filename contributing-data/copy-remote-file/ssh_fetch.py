#!/usr/bin/env python3
"""Daemon: runs commands on servers over SSH and copies files, on a cron schedule.

The servers and tasks are processed one after the other. With a [git] section the files are
copied into an existing clone, committed one by one and pushed at the end.

Usage:    ./ssh_fetch.py [-c config.toml]
Requires: Python >= 3.11, paramiko, croniter, OpenSSH client tools; git for [git]

The SSH keys are unlocked once at startup and held by a private ssh-agent.
"""

import argparse
import logging
import os
import signal
import sys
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
from jobs import (
    DEFAULT_MAX_OUTPUT_BYTES,
    Server,
    Task,
    parse_servers,
)
from key_agent import KeyAgent, running_agent
from transfer import download

# Longest single sleep, so that a corrected system clock is noticed soon
MAX_SLEEP_SECONDS = 60
KEEPALIVE_SECONDS = 30
# A download that receives nothing for this long is aborted
DEFAULT_TRANSFER_TIMEOUT = 300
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

    if not cfg.get("schedule", {}).get("cron"):
        raise FetchError("Missing configuration entry: [schedule] cron")
    if "git" not in cfg and not cfg.get("output", {}).get("local_dir"):
        raise FetchError("Missing configuration entry: [output] local_dir (or a [git] section)")
    parse_servers(cfg)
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
    return Path(cfg.get("ssh", {}).get("known_hosts", "~/.ssh/known_hosts")).expanduser()


def connect(cfg: dict, server: Server, key: paramiko.PKey) -> paramiko.SSHClient:
    ssh = cfg.get("ssh", {})
    client = paramiko.SSHClient()
    client.load_host_keys(str(known_hosts_path(cfg)))
    # Unknown servers are rejected (protection against man-in-the-middle)
    client.set_missing_host_key_policy(paramiko.RejectPolicy())
    try:
        client.connect(
            hostname=server.host,
            port=server.port,
            username=server.user,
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
    """Runs the command. It and its output may hold secrets, so they are only logged on request."""
    if log_output:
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
        hint = "" if log_output else " Set log_output = true in the task to see its output."
        raise FetchError(f"Command failed (exit code {status}), nothing is copied.{hint}")


def run_task(
    cfg: dict,
    client: paramiko.SSHClient,
    server: Server,
    task: Task,
    local_dir: Path,
    repo: GitRepo | None,
) -> None:
    """Command, copy and commit of one task on a connected server."""
    log.info("%s: running the command for %s", server.name, task.remote_file)
    run_command(
        client,
        task.command,
        task.command_timeout,
        log_output=task.log_output,
        max_output=task.max_output_bytes,
    )
    target = local_dir / task.local_file
    timeout = cfg.get("ssh", {}).get("transfer_timeout", DEFAULT_TRANSFER_TIMEOUT)
    # From the top of the clone, so that no folder on the way is a link
    download(
        client,
        task.remote_file,
        target,
        timeout,
        root=repo.repo_dir if repo else local_dir,
        max_bytes=task.max_download_bytes,
    )
    log.info("Copied: %s", target)
    if repo:
        repo.commit(target, datetime.now(get_timezone(cfg)), server.name)


def log_failure(what: str, exc: Exception) -> None:
    if isinstance(exc, FetchError):
        log.error("%s failed: %s", what, exc)
    elif isinstance(exc, (paramiko.SSHException, OSError, EOFError)):
        log.error("%s failed, SSH/network error: %s", what, exc or type(exc).__name__)
    else:
        log.error("%s failed with an unexpected error", what, exc_info=exc)


def run_server(
    cfg: dict,
    server: Server,
    key: paramiko.PKey,
    local_dir: Path,
    repo: GitRepo | None = None,
) -> int:
    """All tasks of one server; returns how many failed. A failure skips nothing else."""
    log.info("Server %s (%s)", server.name, server.host)
    try:
        client = connect(cfg, server, key)
    except Exception as exc:  # noqa: BLE001 - logged, the other servers still run
        log_failure(f"Connecting to {server.name}", exc)
        return len(server.tasks)
    failed = 0
    with client:
        for task in server.tasks:
            try:
                run_task(cfg, client, server, task, local_dir, repo)
            except Exception as exc:  # noqa: BLE001 - logged, the other tasks still run
                log_failure(f"{server.name}: {task.remote_file}", exc)
                failed += 1
    return failed


def fetch(
    cfg: dict,
    servers: tuple[Server, ...],
    keys: dict[str, paramiko.PKey],
    local_dir: Path,
    repo: GitRepo | None = None,
) -> int:
    """One run: pull, then every server and task, then push. Returns the number of failures."""
    if repo:
        repo.pull()
        repo.prepare_target_dir()
    failed = sum(
        run_server(cfg, server, keys[server.private_key], local_dir, repo) for server in servers
    )
    if repo:
        repo.push()
    return failed


def run_job(
    cfg: dict,
    servers: tuple[Server, ...],
    keys: dict[str, paramiko.PKey],
    local_dir: Path,
    repo: GitRepo | None = None,
) -> bool:
    """One run. A failure is logged and never stops the daemon."""
    total = sum(len(server.tasks) for server in servers)
    try:
        failed = fetch(cfg, servers, keys, local_dir, repo)
    except Exception as exc:  # noqa: BLE001 - a failed run never stops the daemon
        # Pull or push: nothing was fetched, or the commits are sent by the next run
        log_failure("Run", exc)
        return False
    if failed:
        log.error("Run finished: %d of %d tasks failed", failed, total)
        return False
    log.info("Done: %d of %d tasks succeeded", total, total)
    return True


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


def unlock_keys(
    agent: KeyAgent, servers: tuple[Server, ...]
) -> dict[str, paramiko.PKey]:
    """One entry per key file; a key used by several servers is unlocked only once."""
    keys: dict[str, paramiko.PKey] = {}
    for server in servers:
        if server.private_key not in keys:
            path = Path(server.private_key).expanduser()
            public = agent.unlock(path, f"server-{len(keys)}")
            keys[server.private_key] = agent.agent_key(public)
    return keys


def prepare(
    config_path: Path, agent: KeyAgent
) -> tuple[dict, tuple[Server, ...], dict[str, paramiko.PKey], Path, GitRepo | None]:
    """Everything that must work before the daemon starts."""
    cfg = load_config(config_path)
    servers = parse_servers(cfg)
    config_dir = config_path.resolve().parent
    if not known_hosts_path(cfg).is_file():
        raise FetchError(f"known_hosts file not found: {known_hosts_path(cfg)}")

    repo = git_repo.from_config(cfg["git"], config_dir) if "git" in cfg else None
    if repo:
        repo.check()
        repo.prepare_target_dir()
        local_dir = repo.target_dir
    else:
        local_dir = Path(cfg["output"]["local_dir"]).expanduser()
        if not local_dir.is_absolute():
            local_dir = config_dir / local_dir
        local_dir.mkdir(parents=True, exist_ok=True)
    if not os.access(local_dir, os.W_OK):
        raise FetchError(f"Download folder is not writable by user ID {os.getuid()}: {local_dir}")

    keys = unlock_keys(agent, servers)
    if repo and repo.auth == "ssh":
        git_pub = agent.unlock(Path(cfg["git"]["ssh_key"]).expanduser(), "git")
        command = git_repo.ssh_command(git_pub, known_hosts_path(cfg).resolve())
        repo = replace(repo, ssh_command=command)
    elif repo:
        repo = replace(repo, token=git_repo.load_token(cfg["git"].get("token_file")))
    return cfg, servers, keys, local_dir, repo


def main() -> int:
    parser = argparse.ArgumentParser(description="Run commands over SSH and fetch files on a schedule.")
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
            cfg, servers, keys, local_dir, repo = prepare(args.config, agent)
            tz = get_timezone(cfg)
            setup_logging(tz)
            log.info("Keys unlocked, schedule: %s (%s)", cfg["schedule"]["cron"], tz)
            run_forever(lambda: run_job(cfg, servers, keys, local_dir, repo), cfg["schedule"]["cron"], tz)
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

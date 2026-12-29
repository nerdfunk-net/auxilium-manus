"""The servers and tasks of config.toml, checked before anything connects."""

import math
import posixpath
import re
import unicodedata
from dataclasses import dataclass
from pathlib import PurePosixPath

from errors import FetchError

# A command that prints more than this fails the run
DEFAULT_MAX_OUTPUT_BYTES = 10 * 1024 * 1024
# A larger remote file fails the task
DEFAULT_MAX_DOWNLOAD_BYTES = 10 * 1024 * 1024
DEFAULT_PORT = 22
DEFAULT_LOCAL_FILE = "{server}/"  # followed by the name of remote_file
# The name is used in paths, so it may not contain separators or start with a dot
SERVER_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


@dataclass(frozen=True)
class Task:
    command: str
    remote_file: str
    # Destination below the target folder, with "{server}" already replaced
    local_file: str
    command_timeout: float | None = None
    log_output: bool = False
    max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES
    max_download_bytes: int = DEFAULT_MAX_DOWNLOAD_BYTES


@dataclass(frozen=True)
class Server:
    name: str
    host: str
    port: int
    user: str
    private_key: str
    tasks: tuple[Task, ...]


def remote_name(remote_file: str) -> str:
    """The file name of remote_file; rejects paths that do not name a file."""
    _check_characters(remote_file, "remote_file")
    name = posixpath.basename(remote_file.removeprefix("~/"))
    if name in ("", ".", ".."):
        raise FetchError(f"remote_file must be a file, not a directory: {remote_file!r}")
    return name


def parse_servers(cfg: dict) -> tuple[Server, ...]:
    """Builds the servers from [[server]], [[task]] and [ssh] private_key."""
    entries = _tables(cfg.get("server"), "[[server]]")
    shared = _tables(cfg["task"], "[[task]]") if "task" in cfg else []
    ssh = cfg.get("ssh", {})
    for key in ("connect_timeout", "transfer_timeout"):
        check_positive(ssh, key, "[ssh]")
    default_key = ssh.get("private_key")
    servers = tuple(
        _server(entry, number, shared, default_key) for number, entry in enumerate(entries, 1)
    )
    _check_unique_names(servers)
    _check_destinations(servers)
    return servers


def check_positive(entry: dict, key: str, where: str, *, zero: bool = False) -> None:
    """A number of seconds; "zero" also allows 0."""
    value = entry.get(key, 1)
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
        or (value == 0 and not zero)
    ):
        raise FetchError(f"{where} {key} must be a number {'of 0 or more' if zero else 'above 0'}.")


def _integer(entry: dict, key: str, where: str, default: int, highest: int | None = None) -> int:
    value = entry.get(key, default)
    if type(value) is not int or value < 1 or (highest and value > highest):
        limit = f"from 1 to {highest}" if highest else "above 0"
        raise FetchError(f"{where} {key} must be a whole number {limit}.")
    return value


def _check_characters(value: str, label: str) -> None:
    if any(unicodedata.category(char) == "Cc" for char in value):
        raise FetchError(f"{label} contains a control character: {value!r}")


def _fold(name: str) -> str:
    """Equal for names that are one file on a volume that ignores case (macOS, Windows)."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFD", name).casefold())


def _tables(value: object, label: str) -> list[dict]:
    if isinstance(value, dict):
        raise FetchError(f"Write {label} with double brackets; single ones are the old format.")
    if not isinstance(value, list) or not value or not all(isinstance(v, dict) for v in value):
        raise FetchError(f"At least one {label} block is needed.")
    return value


def _required(entry: dict, key: str, where: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value:
        raise FetchError(f"Missing configuration entry: {where} {key}")
    return value


def _server(entry: dict, number: int, shared: list[dict], default_key: object) -> Server:
    name = _required(entry, "name", f"[[server]] number {number}")
    where = f"server {name!r}:"
    if not SERVER_NAME.fullmatch(name):
        raise FetchError(f"{where} the name may only contain letters, digits, '.', '_' and '-'.")
    key = entry.get("private_key") or default_key
    if not isinstance(key, str) or not key:
        raise FetchError(f"{where} no private_key, set it here or in [ssh].")
    tasks = _tables(entry["task"], "[[server.task]]") if "task" in entry else shared
    if not tasks:
        raise FetchError(f"{where} no task, add a [[task]] or [[server.task]] block.")
    return Server(
        name=name,
        host=_required(entry, "host", where),
        port=_integer(entry, "port", where, DEFAULT_PORT, 65535),
        user=_required(entry, "user", where),
        private_key=key,
        tasks=tuple(_task(task, name) for task in tasks),
    )


def _task(entry: dict, server: str) -> Task:
    where = f"task of server {server!r}:"
    remote_file = _required(entry, "remote_file", where)
    name = remote_name(remote_file)
    if "local_file" in entry:
        template = _required(entry, "local_file", where)
        path = template.replace("{server}", server)
        if "{" in path or "}" in path:
            raise FetchError(f"local_file may only use the placeholder {{server}}: {template!r}")
        local_file = _destination(path, template)
    else:
        local_file = _destination(DEFAULT_LOCAL_FILE.format(server=server) + name, remote_file)
    check_positive(entry, "command_timeout", where, zero=True)
    return Task(
        command=_required(entry, "command", where),
        remote_file=remote_file,
        local_file=local_file,
        command_timeout=entry.get("command_timeout") or None,
        log_output=entry.get("log_output") is True,
        max_output_bytes=_integer(entry, "max_output_bytes", where, DEFAULT_MAX_OUTPUT_BYTES),
        max_download_bytes=_integer(
            entry, "max_download_bytes", where, DEFAULT_MAX_DOWNLOAD_BYTES
        ),
    )


def _destination(path: str, source: str) -> str:
    """A normalised relative path; it must stay inside the target folder.

    "source" is the configured value the path comes from, for the message.
    """
    _check_characters(path, "local_file")
    parts = PurePosixPath(path).parts
    if (
        not parts
        or path.startswith(("/", "~"))
        or path.endswith(("/", "/."))
        or any(part == ".." or part.lower() == ".git" for part in parts)
    ):
        raise FetchError(f"local_file (the destination) must be a relative path to a file, without .git: {source!r}")
    return "/".join(parts)


def _check_unique_names(servers: tuple[Server, ...]) -> None:
    folded = [_fold(server.name) for server in servers]
    if duplicates := sorted({s.name for s in servers if folded.count(_fold(s.name)) > 1}):
        raise FetchError(f"Server names must be unique, also ignoring case: {', '.join(duplicates)}")


def _check_destinations(servers: tuple[Server, ...]) -> None:
    used: dict[str, tuple[str, str]] = {}  # folded path: (server, path)
    for server in servers:
        for task in server.tasks:
            if other := used.get(_fold(task.local_file)):
                raise FetchError(
                    f"Servers {other[0]!r} and {server.name!r} write the same file:"
                    f" {task.local_file} (use {{server}} in local_file)"
                )
            used[_fold(task.local_file)] = (server.name, task.local_file)
    for destination in used:
        for parent in PurePosixPath(destination).parents:
            if str(parent) in used:
                raise FetchError(f"{used[str(parent)][1]} is used both as a file and as a folder.")

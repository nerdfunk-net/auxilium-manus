"""Read a device's backed-up configuration from a ``device_configs`` git repository.

Doc: doc/plans/AI_CONFIG_FROM_GIT.md. The model names a device and a kind (running / startup); the
path comes from the template stored on the repository row (``config_path_running`` /
``config_path_startup``), rendered in code with the ``read-config`` placeholder language. Nothing
here lets the model choose a path, a ref or a repository location.

The pure parts (``build_device_context``, ``render_path``, ``contain``, ``read_backup_text``) are
separate from ``DbConfigBackupReader`` so they can be tested with a temporary directory.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import stat
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

import service_factory
from core.database import SessionLocal
from core.regex_isolated import run_regex
from dependencies import nautobot_credentials_from_source_id
from models.workflow_context import DeviceContext
from services.ai_assistant.device_access import (
    DeviceAccessError,
    DeviceResolver,
    ResolvedDevice,
    management_host,
)
from services.auth.login_rate_limiter import RateLimitExceededError
from services.auth.rbac_service import RBACService
from services.git import safe_read
from services.git.commit_info import last_commit_of
from services.git.repository_service import GitRepositoryService
from services.git.sync import agit_checkout
from services.workflow_context.device_template import (
    TemplateRenderOptions,
    TemplateResolutionError,
    render_device_template,
    unresolved_placeholders,
)

logger = logging.getLogger(__name__)

ConfigKind = Literal["running", "startup"]
CATEGORY = "device_configs"
MAX_CONFIG_CHARS = 2_000_000
RATE_BUCKET = "ai-config-backup"
RATE_ATTEMPTS = 20
RATE_WINDOW_SECONDS = 60
# A search checks out and scans the whole repository, so it gets its own, tighter budget.
SEARCH_RATE_BUCKET = "ai-config-search"
SEARCH_RATE_ATTEMPTS = 6
# Same caps as the get-from-config step (services/git/content_search_service.py).
MAX_SEARCH_FILES = 5000
MAX_SEARCH_FILE_BYTES = 1024 * 1024
# One regex job gets at most this many files / bytes, so the child's stdin and time stay small.
REGEX_BATCH_FILES = 100
REGEX_BATCH_BYTES = 2_000_000
MAX_LINES_PER_DEVICE = 3
MAX_LINE_CHARS = 200
# Below the 90 s the repository lease can be waited for (services/git/repo_lock.py): a search must
# not keep a change-request checkout or a backup read of the same repository waiting longer.
SEARCH_DEADLINE_SECONDS = 30.0
MAX_CONCURRENT_SEARCHES = 2
_KEY_IN_MESSAGE = re.compile(r"\{([a-zA-Z0-9_.]+)\}")


class SearchSlots:
    """How many config searches run at once. A reader takes a slot for the whole search.

    A plain counter, not an ``asyncio.Semaphore``: nothing awaits between the check and the take,
    and a semaphore binds to one event loop. One instance (``SHARED_SEARCH_SLOTS``) is shared by
    the readers of a process, so the cap is per process; tests pass their own.
    """

    def __init__(self, size: int = MAX_CONCURRENT_SEARCHES) -> None:
        self.size = size
        self.active = 0

    def try_take(self) -> bool:
        if self.active >= self.size:
            return False
        self.active += 1
        return True

    def release(self) -> None:
        self.active -= 1


SHARED_SEARCH_SLOTS = SearchSlots()


class ConfigBackupError(Exception):
    """The message is fixed text, safe to show to the user and to the model."""


class ConfigBackupDeniedError(ConfigBackupError):
    def __init__(self) -> None:
        super().__init__("You are not allowed to read files from git repositories")


@dataclass(frozen=True)
class BackupRepository:
    name: str
    branch: str
    kinds: tuple[ConfigKind, ...]
    last_sync: str | None


@dataclass(frozen=True)
class ConfigBackup:
    text: str
    repository: str
    committed_at: str | None  # ISO 8601 UTC of the last commit that touched the file
    truncated: bool = False  # the file is longer than MAX_CONFIG_CHARS; ``text`` is a prefix
    device_id: str = field(kw_only=True)  # the inventory id of the device the file belongs to


@dataclass(frozen=True)
class ConfigSearchHit:
    """One backup file with matches. Two sites can have a device of the same name, so the hit is
    per file: ``path`` tells them apart. ``lines`` are ``(line_number, text)``, already redacted."""

    device: str
    path: str
    lines: tuple[tuple[int, str], ...]


@dataclass(frozen=True)
class ConfigSearchResult:
    repository: str
    branch: str
    kind: ConfigKind
    hits: tuple[ConfigSearchHit, ...]  # at most ``limit`` files, sorted by path
    total_files: int  # files with a match, also those beyond ``limit``
    total_devices: int  # distinct device names among them
    files_scanned: int
    skipped: int  # files not searched (too large, not text, a link, or a stopped regex)
    partial: bool  # the list may be incomplete (skips, a cap, the time budget)
    truncated: bool  # more matching files than ``limit``


class ConfigBackupReader(Protocol):
    async def list_repositories(self) -> list[BackupRepository]: ...

    async def read(
        self, device_name: str, kind: ConfigKind, repository: str | None
    ) -> ConfigBackup: ...

    async def search(
        self,
        query: str,
        mode: Literal["text", "regex"],
        kind: ConfigKind,
        case_sensitive: bool,
        repository: str | None,
        limit: int,
        redact: Callable[[str], str],
    ) -> ConfigSearchResult: ...


def build_device_context(device: ResolvedDevice, nautobot_bag: dict[str, Any]) -> DeviceContext:
    """The minimal context the placeholder renderer needs (``device.*`` and ``nautobot.*``)."""
    return DeviceContext(
        id=device.device_id,
        name=device.name,
        hostname=device.name,
        platform=device.platform,
        network_driver=device.network_driver,
        primary_ip4=device.host or None,
        source="nautobot",
        source_id=device.source_id,
        attribute_bags={"nautobot": dict(nautobot_bag)},
    )


def contexts_of(
    source_id: str | None, found: Sequence[Mapping[str, Any]]
) -> dict[str, DeviceContext]:
    """By device id, the context a path template is rendered in; ``found`` are inventory rows
    as ``list_device_identities`` returns them."""
    contexts = {}
    for row in found:
        platform = row.get("platform") or {}
        resolved = ResolvedDevice(
            source_id=source_id or "",
            device_id=row["id"],
            name=row.get("name") or "",
            host=management_host((row.get("primary_ip4") or {}).get("address")),
            platform=platform.get("name"),
            network_driver=platform.get("network_driver"),
        )
        bag = {k: v for k, v in row.items() if k != "location_path"}
        contexts[resolved.device_id] = build_device_context(resolved, bag)
    return contexts


def render_path(template: str, context: DeviceContext) -> str:
    """The relative path for this device; errors name the placeholder, never a value.

    A placeholder without a value is an error even where a workflow step would render it empty:
    ``{device.primary_ip4}.cfg`` must not become the file ``cfg``.
    """
    if empty := unresolved_placeholders(template, context):
        raise ConfigBackupError(
            f"The config path template needs {{{empty[0]}}}, but it is empty for this device"
        )
    try:
        return render_device_template(
            template, context, options=TemplateRenderOptions(strict=True, run_id=None)
        )
    except TemplateResolutionError as exc:
        found = _KEY_IN_MESSAGE.search(str(exc))
        key = f"{{{found.group(1)}}}" if found else "a placeholder"
        raise ConfigBackupError(
            f"The config path template needs {key}, but it is empty for this device"
        ) from exc
    except ValueError as exc:
        raise ConfigBackupError("The config path template gives an unusable path") from exc


_CONTAIN_MESSAGES = {
    "outside": "The config path leaves the repository",
    "symlink": "The backup path is a symbolic link",
    "unreadable": "The backup file cannot be read",
}
_READ_MESSAGES = {
    "missing": "No backup file exists for this device",
    "not_regular": "The backup path is not a regular file",
    "not_utf8": "The backup file is not valid UTF-8 text",
    "unreadable": "The backup file cannot be read",
}


def contain(root: Path, relative: str) -> Path:
    """``root / relative``; refuses a path that leaves ``root``, enters ``.git`` or crosses a link.

    A symlink (a file or a directory) is refused even when it points at another file in the same
    checkout: the bytes of one device must not be reported as another device's backup
    (``services/git/safe_read.py``).
    """
    try:
        return safe_read.contain(root, relative)
    except safe_read.SafeReadError as exc:
        raise ConfigBackupError(
            _CONTAIN_MESSAGES.get(exc.code, _CONTAIN_MESSAGES["unreadable"])
        ) from exc


def read_backup_text(target: Path) -> tuple[str, bool]:
    """``(text, truncated)``: a regular file only (no symlink), strict UTF-8, at most
    ``MAX_CONFIG_CHARS`` characters. Not cached: a backup can be large and is read rarely."""
    try:
        return safe_read.read_text_file(target, max_chars=MAX_CONFIG_CHARS)
    except safe_read.SafeReadError as exc:
        raise ConfigBackupError(_READ_MESSAGES.get(exc.code, _READ_MESSAGES["unreadable"])) from exc


def read_backup_under(root: Path, relative: str) -> tuple[str, bool]:
    """``(text, truncated)`` of ``root / relative``, opened component by component without
    following a link, even one swapped in after a check (``safe_read.read_text_under``)."""
    try:
        return safe_read.read_text_under(root, relative, max_chars=MAX_CONFIG_CHARS)
    except safe_read.SafeReadError as exc:
        message = {**_READ_MESSAGES, **_CONTAIN_MESSAGES}.get(
            exc.code, _READ_MESSAGES["unreadable"]
        )
        raise ConfigBackupError(message) from exc


def last_commit_time(root: Path, relative: str) -> str | None:
    """ISO UTC time of the newest commit touching ``relative``; ``None`` when unknown."""
    try:
        commit = last_commit_of(root, relative)
    except Exception:
        logger.info("AI assistant: commit time of a config backup is unavailable", exc_info=True)
        return None
    return commit.committed_at.isoformat() if commit else None


_TEMPLATE_PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
Candidate = tuple[str, str, int]  # (device, relative path, size in bytes)


def template_to_regex(template: str) -> re.Pattern[str]:
    """Anchored regex for the files a path template can produce; group ``device`` is the name.

    ``{device.name}`` is captured, every other placeholder matches one path segment. A template
    without ``{device.name}`` cannot tell which device a file belongs to and is refused.
    """
    parts: list[str] = []
    seen_device = False
    position = 0
    for found in _TEMPLATE_PLACEHOLDER.finditer(template):
        parts.append(re.escape(template[position : found.start()]))
        if found.group(1) == "device.name":
            parts.append("(?P=device)" if seen_device else "(?P<device>[^/]+)")
            seen_device = True
        else:
            parts.append("[^/]+")
        position = found.end()
    parts.append(re.escape(template[position:]))
    if not seen_device:
        raise ConfigBackupError(
            "This repository's config path template has no {device.name}, so a search cannot "
            "tell which device a file belongs to"
        )
    return re.compile("".join(parts))


def list_backup_files(
    root: Path, pattern: re.Pattern[str], depth: int
) -> tuple[list[Candidate], bool, int]:
    """Readable candidates in walk order, whether the cap stopped the walk, and how many matching
    entries were passed over (a link, not a regular file, or over the size limit).

    Passed-over entries do not use up the ``MAX_SEARCH_FILES`` slots. Hidden directories are never
    entered and directories deeper than the template (``depth`` path segments) are not walked.
    """
    resolved = root.resolve()
    found: list[Candidate] = []
    passed_over = 0
    for current, dirnames, filenames in os.walk(resolved):
        here = Path(current).relative_to(resolved)
        dirnames[:] = (
            [] if len(here.parts) + 1 >= depth else sorted(d for d in dirnames if d[0] != ".")
        )
        for name in sorted(filenames):
            relative = (here / name).as_posix()
            match = pattern.fullmatch(relative)
            if match is None:
                continue
            try:
                info = (resolved / relative).lstat()
            except OSError:
                passed_over += 1
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_SEARCH_FILE_BYTES:
                passed_over += 1
                continue
            if len(found) >= MAX_SEARCH_FILES:
                return found, True, passed_over
            found.append((match.group("device"), relative, info.st_size))
    return found, False, passed_over


def _read_for_search(root: Path, relative: str) -> str | None:
    """The file text, or ``None`` for a link, an oversize file or one that is not UTF-8 text."""
    try:
        target = contain(root, relative)
        info = target.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_SEARCH_FILE_BYTES:
            return None
        text, _truncated = read_backup_text(target)
    except ConfigBackupError, OSError:
        return None
    return text


def _chunks(files: list[Candidate]):
    """Group candidates so one read, and one regex job, stays within the file and byte budget."""
    chunk: list[Candidate] = []
    size = 0
    for item in files:
        if chunk and (len(chunk) >= REGEX_BATCH_FILES or size + item[2] > REGEX_BATCH_BYTES):
            yield chunk
            chunk, size = [], 0
        chunk.append(item)
        size += item[2]
    if chunk:
        yield chunk


def _text_lines(
    text: str, query: str, case_sensitive: bool, max_lines: int
) -> list[tuple[int, str]]:
    needle = query if case_sensitive else query.lower()
    lines: list[tuple[int, str]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if needle in (line if case_sensitive else line.lower()):
            lines.append((number, line))
            if len(lines) >= max_lines:
                break
    return lines


async def _match_lines(
    items: list[tuple[str, str]], query: str, mode: str, case_sensitive: bool, max_lines: int
) -> dict[str, list[tuple[int, str]] | None]:
    """Matching lines per id for ``(id, text)`` items; ``None`` where a regex was stopped.

    Text mode runs in a thread so a large chunk does not hold the event loop; a regex only runs in
    the killable child."""
    if mode == "text":
        return await asyncio.to_thread(
            lambda: {
                key: _text_lines(text, query, case_sensitive, max_lines) for key, text in items
            }
        )
    outcome = await run_regex(
        {
            "op": "search_lines",
            "pattern": query,
            "flags": {"case_insensitive": not case_sensitive},
            "items": [{"id": key, "text": text} for key, text in items],
            "max_lines": max_lines,
        }
    )
    if not outcome.ok:
        if (outcome.error or "").startswith("invalid"):
            raise ConfigBackupError("The regular expression is not valid")
        return {key: None for key, _text in items}  # stopped or busy: reported as partial
    return {
        row["id"]: None if row.get("stopped") else [(n, t) for n, t in row["lines"]]
        for row in outcome.result
    }


def _template_for(repository: dict[str, Any], kind: ConfigKind) -> str | None:
    value = repository.get(f"config_path_{kind}")
    return value.strip() if isinstance(value, str) and value.strip() else None


def _kinds(repository: dict[str, Any]) -> tuple[ConfigKind, ...]:
    kinds: list[ConfigKind] = []
    for kind in ("running", "startup"):
        if _template_for(repository, kind):
            kinds.append(kind)
    return tuple(kinds)


def select_repository(
    repositories: list[dict[str, Any]], kind: ConfigKind, name: str | None
) -> dict[str, Any]:
    """The one active repository with a template for ``kind`` (and ``name``, when given)."""
    usable = [r for r in repositories if _template_for(r, kind) and r.get("is_active", True)]
    if name is not None:
        usable = [r for r in usable if r.get("name") == name]
        if not usable:
            raise ConfigBackupError(f"No config backup repository named '{name}' has a {kind} path")
    if not usable:
        raise ConfigBackupError(f"No git repository has a {kind} config path configured")
    if len(usable) > 1:
        names = ", ".join(sorted(str(r["name"]) for r in usable))
        raise ConfigBackupError(
            f"More than one repository has a {kind} config path ({names}); "
            "ask the user which one, then pass it as 'repository'"
        )
    return usable[0]


AttributeFetcher = Callable[[ResolvedDevice], Awaitable[dict[str, Any]]]
Checkout = Callable[[dict[str, Any]], AbstractAsyncContextManager[Path]]


class DbConfigBackupReader:
    """Reads backups as the calling user. Injectable parts keep the unit tests off the network."""

    def __init__(
        self,
        user_id: int,
        resolver: DeviceResolver,
        *,
        fetch_attributes: AttributeFetcher | None = None,
        checkout: Checkout | None = None,
        load_repositories: Callable[[], list[dict[str, Any]]] | None = None,
        check_permission: Callable[[], None] | None = None,
        check_rate: Callable[[], None] | None = None,
        check_search_rate: Callable[[], None] | None = None,
        search_slots: SearchSlots | None = None,
    ) -> None:
        self._user_id = user_id
        self._slots = search_slots or SHARED_SEARCH_SLOTS
        self._resolver = resolver
        self._fetch_attributes = fetch_attributes or self._nautobot_attributes
        self._checkout = checkout or (lambda repo: agit_checkout(repo))
        self._load_repositories = load_repositories or self._db_repositories
        self._check_permission = check_permission or self._db_permission
        self._check_rate = check_rate or self._rate_limit
        self._check_search_rate = check_search_rate or self._search_rate_limit

    def _db_permission(self) -> None:
        with SessionLocal() as db:
            if not RBACService(db).has_permission(self._user_id, "git.files", "read"):
                raise ConfigBackupDeniedError

    def _rate_limit(self) -> None:
        limiter = service_factory.build_user_rate_limiter(
            RATE_BUCKET, RATE_ATTEMPTS, RATE_WINDOW_SECONDS
        )
        try:
            limiter.check(f"{RATE_BUCKET}:{self._user_id}")
        except RateLimitExceededError as exc:
            raise ConfigBackupError("Too many config backup reads; try again shortly") from exc

    def _search_rate_limit(self) -> None:
        limiter = service_factory.build_user_rate_limiter(
            SEARCH_RATE_BUCKET, SEARCH_RATE_ATTEMPTS, RATE_WINDOW_SECONDS
        )
        try:
            limiter.check(f"{SEARCH_RATE_BUCKET}:{self._user_id}")
        except RateLimitExceededError as exc:
            raise ConfigBackupError("Too many config searches; try again shortly") from exc

    @staticmethod
    def _db_repositories() -> list[dict[str, Any]]:
        with SessionLocal() as db:
            return GitRepositoryService(db).get_repositories(category=CATEGORY, active_only=True)

    async def _nautobot_attributes(self, device: ResolvedDevice) -> dict[str, Any]:
        def credentials() -> Any:
            with SessionLocal() as db:
                return nautobot_credentials_from_source_id(device.source_id, db)

        try:
            creds = await asyncio.to_thread(credentials)
            service = service_factory.build_nautobot_source_service(creds)
            return await service.get_device_attributes(device.device_id, None)
        except Exception as exc:
            logger.info("AI assistant: Nautobot attributes unavailable for a config backup")
            raise ConfigBackupError("The device's inventory attributes could not be read") from exc

    async def list_repositories(self) -> list[BackupRepository]:
        await asyncio.to_thread(self._check_permission)
        repositories = await asyncio.to_thread(self._load_repositories)
        return [
            BackupRepository(
                name=str(r["name"]),
                branch=str(r.get("branch") or ""),
                kinds=_kinds(r),
                last_sync=r.get("last_sync"),
            )
            for r in repositories
            if _kinds(r)
        ]

    async def read(
        self, device_name: str, kind: ConfigKind, repository: str | None
    ) -> ConfigBackup:
        await asyncio.to_thread(self._check_permission)
        await asyncio.to_thread(self._check_rate)
        repositories = await asyncio.to_thread(self._load_repositories)
        chosen = select_repository(repositories, kind, repository)
        try:
            device = await self._resolver.resolve_without_address(device_name)
        except DeviceAccessError as exc:
            raise ConfigBackupError(str(exc)) from exc
        bag = await self._fetch_attributes(device)
        template = _template_for(chosen, kind)
        if template is None:  # select_repository only returns repositories with one
            raise ConfigBackupError(f"No {kind} config path is configured")
        relative = render_path(template, build_device_context(device, bag))
        try:
            async with self._checkout(chosen) as root:
                text, truncated = await asyncio.to_thread(read_backup_under, root, relative)
                committed = await asyncio.to_thread(last_commit_time, root, relative)
        except ConfigBackupError:
            raise
        except Exception as exc:
            logger.exception("AI assistant: config backup checkout failed")
            raise ConfigBackupError(
                "The repository could not be updated or read; try again or ask an administrator"
            ) from exc
        return ConfigBackup(
            text=text,
            repository=str(chosen["name"]),
            committed_at=committed,
            truncated=truncated,
            device_id=device.device_id,
        )

    async def search(
        self,
        query: str,
        mode: Literal["text", "regex"],
        kind: ConfigKind,
        case_sensitive: bool,
        repository: str | None,
        limit: int,
        redact: Callable[[str], str],
    ) -> ConfigSearchResult:
        await asyncio.to_thread(self._check_permission)
        await asyncio.to_thread(self._check_search_rate)
        repositories = await asyncio.to_thread(self._load_repositories)
        chosen = select_repository(repositories, kind, repository)
        template = _template_for(chosen, kind)
        if template is None:  # select_repository only returns repositories with one
            raise ConfigBackupError(f"No {kind} config path is configured")
        pattern = template_to_regex(template)
        if not self._slots.try_take():
            raise ConfigBackupError("Other config searches are running; try again shortly")
        try:
            async with self._checkout(chosen) as root:
                return await self._scan(
                    root,
                    pattern,
                    template,
                    chosen,
                    kind,
                    (query, mode, case_sensitive),
                    limit,
                    redact,
                )
        except ConfigBackupError:
            raise
        except Exception as exc:
            logger.exception("AI assistant: config backup search failed")
            raise ConfigBackupError(
                "The repository could not be updated or read; try again or ask an administrator"
            ) from exc
        finally:
            self._slots.release()

    async def _scan(
        self,
        root: Path,
        pattern: re.Pattern[str],
        template: str,
        chosen: dict[str, Any],
        kind: ConfigKind,
        what: tuple[str, str, bool],
        limit: int,
        redact: Callable[[str], str],
    ) -> ConfigSearchResult:
        deadline = time.monotonic() + SEARCH_DEADLINE_SECONDS
        files, capped, passed_over = await asyncio.to_thread(
            list_backup_files, root, pattern, template.count("/") + 1
        )
        matched: list[tuple[str, str]] = []  # (device, relative path) with a match
        scanned = 0
        skipped = passed_over
        partial = capped or passed_over > 0
        for chunk in _chunks(files):
            if time.monotonic() > deadline:
                partial = True  # out of time: say so rather than hold the repository lease on
                break
            found, read, unread = await self._scan_chunk(root, chunk, what)
            matched.extend(found)
            scanned += read
            skipped += unread
        partial = partial or skipped > passed_over
        matched.sort(key=lambda item: item[1])
        # The hit phase answers to the same deadline: a hit not redacted in time is left out (never
        # shown raw) and the answer says it is partial.
        hits, out_of_time = await self._redacted_hits(root, matched[:limit], what, redact, deadline)
        partial = partial or out_of_time
        return ConfigSearchResult(
            repository=str(chosen["name"]),
            branch=str(chosen.get("branch") or ""),
            kind=kind,
            hits=hits,
            total_files=len(matched),
            total_devices=len({device for device, _relative in matched}),
            files_scanned=scanned,
            skipped=skipped,
            partial=partial,
            truncated=len(matched) > limit,
        )

    @staticmethod
    async def _scan_chunk(
        root: Path, chunk: list[Candidate], what: tuple[str, str, bool]
    ) -> tuple[list[tuple[str, str]], int, int]:
        """Read and search one batch of files: (device, path) of the matches, files searched,
        files that could not be read or searched."""
        query, mode, case_sensitive = what
        texts = await asyncio.to_thread(
            lambda: [(d, r, _read_for_search(root, r)) for d, r, _size in chunk]
        )
        readable = [(d, r, t) for d, r, t in texts if t is not None]
        skipped = len(texts) - len(readable)
        answers = await _match_lines(
            [(r, t) for _d, r, t in readable], query, mode, case_sensitive, 1
        )
        matched: list[tuple[str, str]] = []
        scanned = 0
        for device, relative, _text in readable:
            lines = answers.get(relative)
            if lines is None:
                skipped += 1
                continue
            scanned += 1
            if lines:
                matched.append((device, relative))
        return matched, scanned, skipped

    @staticmethod
    async def _redacted_hits(
        root: Path,
        matched: list[tuple[str, str]],
        what: tuple[str, str, bool],
        redact: Callable[[str], str],
        deadline: float,
    ) -> tuple[tuple[ConfigSearchHit, ...], bool]:
        """The lines to show: the WHOLE file is redacted first and the lines are taken from that
        text, so a secret that straddles a cut, or a private-key block, is already gone (the same
        order ``get_config_backup`` uses). A line the redaction changed so it no longer matches is
        not shown. Returns the hits and whether the deadline cut the list."""
        query, mode, case_sensitive = what
        hits: list[ConfigSearchHit] = []
        for device, relative in matched:
            if time.monotonic() > deadline:
                return tuple(hits), True
            text = await asyncio.to_thread(_read_for_search, root, relative)
            lines: list[tuple[int, str]] = []
            if text is not None:
                try:
                    safe = await asyncio.to_thread(redact, text)
                except ValueError:  # redaction budget exceeded: show no line rather than raw text
                    safe = None
                if safe is not None:
                    answer = await _match_lines(
                        [(relative, safe)], query, mode, case_sensitive, MAX_LINES_PER_DEVICE
                    )
                    lines = [(n, t[:MAX_LINE_CHARS]) for n, t in (answer.get(relative) or [])]
            hits.append(ConfigSearchHit(device, relative, tuple(lines)))
        return tuple(hits), False

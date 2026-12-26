"""The config search over devices from the inventory (GENERIC_QUERY.md §66.20).

The inventory is the starting point, not the files: that is the only way to say which devices do
NOT have a text. Every selected device ends up with a match, without one (its file was read
completely) or unknown.
"""

from __future__ import annotations

import asyncio
import logging
import os
import stat
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, Protocol

from services.ai_assistant import config_backup as cb
from services.ai_assistant.inventory_contract import InventoryReader

logger = logging.getLogger(__name__)

# Keeps a device or drops it; built only once the inventory may be read.
DeviceFilter = Callable[[dict[str, Any]], bool]
_What = tuple[str, str, bool]  # (query, mode, case sensitive)


@dataclass(frozen=True)
class DeviceResult:
    """What the backup of one selected device says. ``reason`` is set for ``unknown`` only."""

    device_id: str
    device: str
    location: str
    path: str | None
    result: Literal["match", "no_match", "unknown"] = "unknown"
    reason: str | None = None
    lines: tuple[tuple[int, str], ...] = ()
    # Why a device with a match has no quoted line.
    lines_missing: Literal["limit", "time_limit", "not_quotable"] | None = None


@dataclass(frozen=True)
class DeviceSearchResult:
    repository: str
    branch: str
    kind: cb.ConfigKind
    source_id: str | None
    devices: tuple[DeviceResult, ...]  # every selected device exactly once


class DeviceInventory(Protocol):
    """What the search needs from the inventory (``DbDatasetReader``)."""

    source_id: str | None

    async def held_permissions(self, required: Collection[str]) -> frozenset[str]: ...

    async def devices(self) -> list[dict[str, Any]]: ...

    async def inventory(self) -> InventoryReader: ...


class DbDeviceSearchReader(cb.DbConfigBackupReader):
    """The config backup reader that can also answer over inventory devices."""

    def __init__(
        self, user_id: int, resolver: Any, *, scope: DeviceInventory, **parts: Any
    ) -> None:
        super().__init__(user_id, resolver, **parts)
        self.scope = scope

    async def search_devices(
        self,
        query: str,
        mode: Literal["text", "regex"],
        kind: cb.ConfigKind,
        case_sensitive: bool,
        repository: str | None,
        limit: int,
        redact: Callable[[str], str],
        *,
        keep: Callable[[], Awaitable[DeviceFilter]],
    ) -> DeviceSearchResult:
        """Every device ``keep`` accepts, with match, no_match or unknown; matching lines for
        the first ``limit`` by name, and for the others why there are none. The caller has
        checked the inventory permission and switch."""
        await asyncio.to_thread(self._check_permission)
        await asyncio.to_thread(self._check_search_rate)
        repositories = await asyncio.to_thread(self._load_repositories)
        chosen = cb.select_repository(repositories, kind, repository)
        template = (chosen.get(f"config_path_{kind}") or "").strip()
        rows = await self.scope.devices()
        accepts = await keep()
        source_id = self.scope.source_id
        targets, every_path = _targets(source_id, rows, template, accepts)
        if not self._slots.try_take():
            raise cb.ConfigBackupError("Other config searches are running; try again shortly")
        try:
            async with self._checkout(chosen) as root:
                what = (query, mode, case_sensitive)
                found = await self._search_targets(root, targets, every_path, what, limit, redact)
        except cb.ConfigBackupError:
            raise
        except Exception as exc:
            logger.exception("AI assistant: config backup search failed")
            raise cb.ConfigBackupError(
                "The repository could not be updated or read; try again or ask an administrator"
            ) from exc
        finally:
            self._slots.release()
        branch = str(chosen.get("branch") or "")
        return DeviceSearchResult(str(chosen["name"]), branch, kind, source_id, found)

    async def _search_targets(
        self,
        root: Path,
        targets: list[DeviceResult],
        every_path: list[str],
        what: _What,
        limit: int,
        redact: Callable[[str], str],
    ) -> tuple[DeviceResult, ...]:
        done = {t.device_id: t for t in targets if t.path is None or t.reason}
        pending = [t for t in targets if t.device_id not in done]
        files: list[cb.Candidate] = []
        for target, size in await asyncio.to_thread(_inspect, root, pending, every_path):
            if isinstance(size, str):
                done[target.device_id] = replace(target, reason=size)
            else:
                files.append((target.device_id, str(target.path), size))
        # Set after the file checks, so a large inventory does not spend the search's time.
        deadline = time.monotonic() + cb.SEARCH_DEADLINE_SECONDS
        by_id = {t.device_id: t for t in targets}
        for chunk in cb._chunks(files):
            if time.monotonic() > deadline:
                break
            for device_id, lines in await _match_chunk(root, chunk, what):
                target = by_id[device_id]
                if lines is None:
                    done[device_id] = replace(target, reason="not_readable")
                else:
                    done[device_id] = replace(target, result="match" if lines else "no_match")
        ordered = [done.get(t.device_id) or replace(t, reason="time_limit") for t in targets]
        return await self._with_lines(root, ordered, what, limit, redact, deadline)

    async def _with_lines(
        self,
        root: Path,
        results: list[DeviceResult],
        what: _What,
        limit: int,
        redact: Callable[[str], str],
        deadline: float,
    ) -> tuple[DeviceResult, ...]:
        """The redacted matching lines, or why a match has none: nothing is left out silently."""
        matched = sorted(
            (r for r in results if r.result == "match"), key=lambda r: (r.device, r.device_id)
        )
        hits, _out_of_time = await self._redacted_hits(
            root, [(r.device_id, str(r.path)) for r in matched[:limit]], what, redact, deadline
        )
        quoted = {hit.device: hit.lines for hit in hits}  # absent: the time ran out
        beyond = {r.device_id for r in matched[limit:]}

        def complete(found: DeviceResult) -> DeviceResult:
            if found.result != "match":
                return found
            if found.device_id in beyond:
                return replace(found, lines_missing="limit")
            if found.device_id not in quoted:
                return replace(found, lines_missing="time_limit")
            lines = quoted[found.device_id]
            return replace(found, lines=lines, lines_missing=None if lines else "not_quotable")

        return tuple(complete(r) for r in results)


async def _match_chunk(
    root: Path, chunk: Sequence[cb.Candidate], what: _What
) -> list[tuple[str, list[tuple[int, str]] | None]]:
    """(device id, matching lines) per file; ``None`` for a file that was not searched."""
    query, mode, case_sensitive = what
    texts = await asyncio.to_thread(
        lambda: [(d, r, cb._read_for_search(root, r)) for d, r, _size in chunk]
    )
    answers = await cb._match_lines(
        [(r, t) for _d, r, t in texts if t is not None], query, mode, case_sensitive, 1
    )
    return [(d, None if t is None else answers.get(r)) for d, r, t in texts]


def _targets(
    source_id: str | None,
    rows: Sequence[Mapping[str, Any]],
    template: str,
    accepts: DeviceFilter,
) -> tuple[list[DeviceResult], list[str]]:
    """The selected devices with their backup path, or why there is none, and the path of every
    device of the WHOLE inventory: a file several of them name cannot be attributed to one."""
    contexts = cb.contexts_of(source_id, rows)
    paths: dict[str, str] = {}
    for device_id, context in contexts.items():
        try:
            paths[device_id] = cb.render_path(template, context)
        except cb.ConfigBackupError:  # noqa: S112 - answered as path_unbuildable
            continue
    uses = Counter(paths.values())
    targets = []
    for row in rows:
        if not accepts(dict(row)):
            continue
        path = paths.get(row["id"])
        reason = None
        if path is None:
            reason = "path_unbuildable"
        elif uses[path] > 1:
            reason = "shared_backup_file"
        targets.append(
            DeviceResult(
                row["id"],
                row.get("name") or "",
                row.get("location_path") or "",
                path,
                reason=reason,
            )
        )
    return targets, list(paths.values())


def _stat(root: Path, relative: str) -> os.stat_result | str:
    """The file's status, or why it cannot be searched."""
    try:
        return cb.contain(root, relative).lstat()
    except FileNotFoundError:
        return "no_backup"
    except cb.ConfigBackupError, OSError:
        return "not_readable"


def _inspect(
    root: Path, targets: Sequence[DeviceResult], every_path: Sequence[str]
) -> list[tuple[DeviceResult, int | str]]:
    """The size of each target's file, or why it cannot be searched. Blocking.

    Sharing is decided by the file itself (device and inode), not by its name: on a
    case-insensitive checkout ``r1.cfg`` and ``R1.cfg`` are one file."""
    status = {path: _stat(root, path) for path in set(every_path)}
    named_by = Counter(
        (info.st_dev, info.st_ino)
        for path in every_path
        if not isinstance(info := status[path], str)
    )
    found: list[tuple[DeviceResult, int | str]] = []
    for target in targets:
        info = status[str(target.path)]
        if isinstance(info, str):
            found.append((target, info))
        elif named_by[(info.st_dev, info.st_ino)] > 1:
            found.append((target, "shared_backup_file"))
        elif not stat.S_ISREG(info.st_mode) or info.st_size > cb.MAX_SEARCH_FILE_BYTES:
            found.append((target, "not_readable"))
        else:
            found.append((target, info.st_size))
    return found

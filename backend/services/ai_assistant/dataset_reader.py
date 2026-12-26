"""Loads the rows of a dataset as the calling user (doc/ai_toolchain/GENERIC_QUERY.md §66)."""

from __future__ import annotations

import asyncio
import logging
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from nautobot_read.client import NautobotError, TooManyRowsError
from nautobot_read.queries.custom_fields import list_device_custom_fields
from nautobot_read.queries.dcim import list_device_identities

import service_factory
from core.config import settings
from core.database import SessionLocal
from repositories.device_data_records_repository import DeviceDataRecordRepository
from services.ai_assistant.config_backup import (
    ConfigBackupError,
    build_device_context,
    render_path,
)
from services.ai_assistant.controller_reader import BudgetExceededError
from services.ai_assistant.device_access import ResolvedDevice, management_host
from services.ai_assistant.inventory_contract import InventoryReader
from services.ai_assistant.inventory_reader import DbInventoryReader
from services.ai_assistant.nautobot_query_reader import (
    DbNautobotQueryReader,
    NautobotAccessError,
    NautobotQueryReader,
)
from services.auth.login_rate_limiter import RateLimitExceededError
from services.auth.rbac_service import RBACService
from services.datasets.config_backups import (
    CONFIG_BACKUPS,
    FILE_FIELDS,
    MARKER_FIELDS,
    FileKey,
    InventoryDevice,
    build_rows,
    scan_files,
)
from services.datasets.definition import DatasetDef
from services.datasets.devices import (
    DEVICES,
    build_device_rows,
    devices_dataset,
    unreadable_fields,
)
from services.datasets.query import DatasetError
from services.git.repository_service import GitRepositoryService
from services.git.sync import agit_checkout
from services.workflow_context.placeholder_template import render_placeholder_template

logger = logging.getLogger(__name__)

RATE_BUCKET = "ai-dataset-query"
_KINDS = ("running", "startup")


@dataclass(frozen=True)
class LoadedRows:
    rows: list[dict[str, Any]]
    # Sentences for the model about what the rows cannot say.
    notes: tuple[str, ...]
    # Audit references (ids and configured names only).
    refs: frozenset[str]
    # Inventory id by device name, only for names that are unique.
    device_ids: Mapping[str, str]


class DatasetReader(Protocol):
    async def held_permissions(self, required: Collection[str]) -> frozenset[str]:
        """Which of ``required`` (``resource:action``) the user holds now."""
        ...

    # The Nautobot source read last, for the audit line.
    source_id: str | None

    async def charge(self) -> None:
        """Spend one slot of ``ai-dataset-query``; ``DatasetError`` when there is none. Call
        before the first read of a tool call."""
        ...

    async def inventory(self) -> InventoryReader:
        """The glossary and filter evaluation of the Nautobot source the datasets read."""
        ...

    async def definition(self, dataset: str) -> DatasetDef:
        """The dataset with all its fields; for ``devices`` this reads Nautobot's custom field
        definitions, once per reader. Call only after the base rights and the custom field
        switch are checked."""
        ...

    async def load(
        self,
        dataset: str,
        fields: Collection[str],
        names: Collection[str] | None = None,
        ids: Collection[str] | None = None,
    ) -> LoadedRows:
        """The rows of ``dataset``; ``fields`` says what the query reads and ``names``, when the
        query is about named devices, which of them (``None`` = all). Raises ``DatasetError``.
        ``ids`` keeps only those devices. The caller has already checked permissions and
        switches."""
        ...


Checkout = Callable[[dict[str, Any]], AbstractAsyncContextManager[Path]]


class DbDatasetReader:
    """Injectable parts keep the unit tests off the network and the database."""

    def __init__(
        self,
        user_id: int,
        *,
        nautobot: NautobotQueryReader | None = None,
        checkout: Checkout | None = None,
        load_repositories: Callable[[], list[dict[str, Any]]] | None = None,
        load_markers: Callable[[str, Sequence[str]], dict[str, datetime]] | None = None,
        holds: Callable[[Collection[str]], frozenset[str]] | None = None,
        check_rate: Callable[[], None] | None = None,
    ) -> None:
        self._user_id = user_id
        self._nautobot = nautobot or DbNautobotQueryReader(user_id)
        self._checkout = checkout or (lambda repo: agit_checkout(repo))
        self._load_repositories = load_repositories or self._db_repositories
        self._load_markers = load_markers or self._db_markers
        self._holds = holds or self._db_holds
        self._check_rate = check_rate or self._rate_limit
        self.source_id: str | None = None
        self._custom: list[dict[str, Any]] | None = None

    def _db_holds(self, required: Collection[str]) -> frozenset[str]:
        with SessionLocal() as db:
            rbac = RBACService(db)
            return frozenset(
                p for p in required if rbac.has_permission(self._user_id, *p.split(":", 1))
            )

    def _rate_limit(self) -> None:
        limiter = service_factory.build_user_rate_limiter(
            RATE_BUCKET, settings.ai_dataset_query_per_minute, 60
        )
        try:
            limiter.check(f"{RATE_BUCKET}:{self._user_id}")
        except RateLimitExceededError as exc:
            raise DatasetError("Too many dataset queries; try again shortly") from exc

    @staticmethod
    def _db_repositories() -> list[dict[str, Any]]:
        with SessionLocal() as db:
            return GitRepositoryService(db).get_repositories(
                category="device_configs", active_only=True
            )

    @staticmethod
    def _db_markers(key: str, names: Sequence[str]) -> dict[str, datetime]:
        with SessionLocal() as db:
            rows = DeviceDataRecordRepository(db).updated_at_by_key(key, names)
            return {name: _as_utc(at) for name, at in rows}

    async def held_permissions(self, required: Collection[str]) -> frozenset[str]:
        return await asyncio.to_thread(self._holds, required)

    async def charge(self) -> None:
        await asyncio.to_thread(self._check_rate)

    async def inventory(self) -> InventoryReader:
        await self._context()
        # No username: only the glossary and filter evaluation are used, not saved inventories.
        return DbInventoryReader(self._user_id, "", self.source_id or "")

    async def definition(self, dataset: str) -> DatasetDef:
        if dataset == CONFIG_BACKUPS.name:
            return CONFIG_BACKUPS
        if dataset != DEVICES.name:
            raise DatasetError(f"Unknown dataset '{dataset}'")
        return devices_dataset(await self._custom_fields(await self._context()))

    async def _custom_fields(self, ctx: Any) -> list[dict[str, Any]]:
        if self._custom is None:
            self._custom = await _definitions(ctx)
        return self._custom

    async def load(
        self,
        dataset: str,
        fields: Collection[str],
        names: Collection[str] | None = None,
        ids: Collection[str] | None = None,
    ) -> LoadedRows:
        if dataset not in (CONFIG_BACKUPS.name, DEVICES.name):
            raise DatasetError(f"Unknown dataset '{dataset}'")
        if dataset == DEVICES.name:
            return await self._load_devices(fields, names, ids)
        return await self._load_config_backups(fields, names, ids)

    async def _load_devices(
        self,
        fields: Collection[str],
        names: Collection[str] | None,
        ids: Collection[str] | None,
    ) -> LoadedRows:
        wants_custom = any(f.startswith("cf_") for f in fields)
        ctx = await self._context()
        custom = await self._custom_fields(ctx) if wants_custom else []
        found = _only(await _listing(ctx, names, custom_fields=wants_custom), ids)
        rows = build_device_rows(found, custom)
        notes = tuple(
            f"Some values of {name} do not fit its type and count as empty."
            for name in unreadable_fields(found, custom)
        )
        return _loaded_devices(rows, found, self.source_id, notes)

    async def _load_config_backups(
        self,
        fields: Collection[str],
        names: Collection[str] | None,
        ids: Collection[str] | None,
    ) -> LoadedRows:
        repositories = [
            r
            for r in await asyncio.to_thread(self._load_repositories)
            if any(_template(r, kind) for kind in _KINDS)
        ]
        if not repositories:
            raise DatasetError("No git repository has a config path configured")
        source_id, devices, contexts = await self._devices(names, ids)
        _check_size(devices, repositories)
        rows: list[dict[str, Any]] = []
        notes: list[str] = []
        now = datetime.now(UTC)
        for repository in repositories:
            more_rows, more_notes = await self._rows_of(repository, devices, contexts, fields, now)
            rows.extend(more_rows)
            notes.extend(more_notes)
        return _loaded(rows, notes, devices, repositories, source_id)

    async def _rows_of(
        self,
        repository: dict[str, Any],
        devices: Sequence[InventoryDevice],
        contexts: Mapping[str, Any],
        fields: Collection[str],
        now: datetime,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        kinds = [k for k in _KINDS if _template(repository, k)]
        files: dict[FileKey, Any] = {}
        notes: list[str] = []
        if FILE_FIELDS & set(fields):
            files, notes = await self._scan(repository, kinds, contexts)
        markers: dict[str, datetime] = {}
        if MARKER_FIELDS & set(fields):
            markers, more = await self._markers(repository, devices, contexts)
            notes = [*notes, *more]
        rows = build_rows(
            devices, kinds, str(repository["name"]), files=files, markers=markers, now=now
        )
        return rows, notes

    async def _context(self) -> Any:
        try:
            ctx = await self._nautobot.context()
        except NautobotAccessError as exc:
            raise DatasetError("Nautobot cannot be read (permission or source)") from exc
        except BudgetExceededError as exc:
            raise DatasetError("Too many Nautobot reads; try again shortly") from exc
        self.source_id = getattr(ctx, "source_id", None)
        return ctx

    async def _devices(
        self, names: Collection[str] | None, ids: Collection[str] | None
    ) -> tuple[str | None, list[InventoryDevice], dict[str, Any]]:
        if names is not None and not names:
            return None, [], {}
        ctx = await self._context()
        found = _only(await _listing(ctx, names), ids)
        source_id = getattr(ctx, "source_id", None)
        devices, contexts = [], {}
        for row in found:
            platform = row.get("platform") or {}
            device = InventoryDevice(
                row["id"], row.get("name") or "", row["location_path"], platform.get("name")
            )
            devices.append(device)
            resolved = ResolvedDevice(
                source_id=source_id or "",
                device_id=device.device_id,
                name=device.name,
                host=management_host((row.get("primary_ip4") or {}).get("address")),
                platform=device.platform,
                network_driver=platform.get("network_driver"),
            )
            bag = {k: v for k, v in row.items() if k != "location_path"}
            contexts[device.device_id] = build_device_context(resolved, bag)
        return source_id, devices, contexts

    async def _scan(
        self, repository: dict[str, Any], kinds: list[str], contexts: Mapping[str, Any]
    ) -> tuple[dict[FileKey, Any], list[str]]:
        paths, reasons = _backup_paths(repository, kinds, contexts)
        try:
            async with self._checkout(repository) as root:
                files = await asyncio.to_thread(scan_files, root, paths)
        except Exception as exc:
            logger.exception("AI assistant: config backup dataset could not read a repository")
            raise DatasetError("The repository could not be updated or read") from exc
        unknown = len(contexts) * len(kinds) - len(files)
        if not unknown:
            return files, []
        why = f" ({'; '.join(sorted(reasons))})" if reasons else ""
        return files, [
            f"Repository '{repository['name']}': the backup file of {unknown} row(s) cannot be "
            f"determined{why}, so their has_backup is unknown (neither true nor false)."
        ]

    async def _markers(
        self,
        repository: dict[str, Any],
        devices: Sequence[InventoryDevice],
        contexts: Mapping[str, Any],
    ) -> tuple[dict[str, datetime], list[str]]:
        template = (repository.get("backup_marker_key") or "").strip()
        if not template:
            return {}, [
                f"Repository '{repository['name']}' has no backup marker key, so last_checked "
                "is unknown for its rows: only the last change is known."
            ]
        count = Counter(d.name for d in devices)
        by_key: dict[str, list[InventoryDevice]] = {}
        ambiguous = 0
        for device in devices:
            if count[device.name] > 1:
                ambiguous += 1
                continue
            key = render_placeholder_template(template, contexts[device.device_id]).strip()
            if key:
                by_key.setdefault(key, []).append(device)
        markers: dict[str, datetime] = {}
        for key, members in by_key.items():
            found = await asyncio.to_thread(self._load_markers, key, [d.name for d in members])
            markers |= {d.device_id: found[d.name] for d in members if d.name in found}
        notes = []
        if ambiguous:
            notes.append(
                f"{ambiguous} devices share their name with another one; their last_checked "
                "is left empty because the marker is stored by name."
            )
        return markers, notes


async def _definitions(ctx: Any) -> list[dict[str, Any]]:
    try:
        return await list_device_custom_fields(ctx)
    except NautobotError as exc:
        raise DatasetError("The custom field definitions could not be read") from exc


async def _listing(
    ctx: Any, names: Collection[str] | None, *, custom_fields: bool = False
) -> list[dict[str, Any]]:
    """The inventory devices (all, or those named) as Nautobot returns them."""
    if names is not None and not names:  # Nautobot reads an empty filter as "every device"
        return []
    try:
        return await list_device_identities(
            ctx,
            max_items=CONFIG_BACKUPS.max_rows,
            names=None if names is None else sorted(names),
            custom_fields=custom_fields,
        )
    except TooManyRowsError as exc:
        raise DatasetError("The inventory has too many devices for this dataset") from exc
    except NautobotError as exc:
        raise DatasetError("Nautobot could not be read") from exc


def _only(found: list[dict[str, Any]], ids: Collection[str] | None) -> list[dict[str, Any]]:
    return found if ids is None else [row for row in found if row["id"] in ids]


def _loaded_devices(
    rows: list[dict[str, Any]],
    found: Sequence[Mapping[str, Any]],
    source_id: str | None,
    notes: tuple[str, ...],
) -> LoadedRows:
    count = Counter(d.get("name") for d in found)
    return LoadedRows(
        rows=rows,
        notes=notes,
        refs=frozenset({f"nautobot:{source_id}"} if source_id else ()),
        device_ids={d["name"]: d["id"] for d in found if count[d.get("name")] == 1},
    )


def _backup_paths(
    repository: Mapping[str, Any], kinds: Sequence[str], contexts: Mapping[str, Any]
) -> tuple[dict[FileKey, str], set[str]]:
    """The path of every device and kind that has one, and why the others have none."""
    paths: dict[FileKey, str] = {}
    reasons: set[str] = set()
    for device_id, context in contexts.items():
        for kind in kinds:
            try:
                paths[(device_id, kind)] = render_path(_template(repository, kind), context)
            except ConfigBackupError as exc:
                reasons.add(str(exc))
    return paths, reasons


def _check_size(
    devices: Sequence[InventoryDevice], repositories: Sequence[Mapping[str, Any]]
) -> None:
    """Too many rows is an error, never a cut list; checked before any repository is read."""
    total = len(devices) * sum(bool(_template(r, k)) for r in repositories for k in _KINDS)
    if total > CONFIG_BACKUPS.max_rows:
        raise DatasetError(
            f"The dataset would have {total} rows, more than {CONFIG_BACKUPS.max_rows}"
        )


def _loaded(
    rows: list[dict[str, Any]],
    notes: list[str],
    devices: Sequence[InventoryDevice],
    repositories: Sequence[Mapping[str, Any]],
    source_id: str | None,
) -> LoadedRows:
    count = Counter(d.name for d in devices)
    refs = {f"config-search:{r['name']}" for r in repositories}
    if source_id:
        refs.add(f"nautobot:{source_id}")
    return LoadedRows(
        rows=rows,
        notes=tuple(notes),
        refs=frozenset(refs),
        device_ids={d.name: d.device_id for d in devices if count[d.name] == 1},
    )


def _template(repository: Mapping[str, Any], kind: str) -> str:
    return (repository.get(f"config_path_{kind}") or "").strip()


def _as_utc(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)

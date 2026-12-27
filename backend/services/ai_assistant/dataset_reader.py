"""Loads the rows of a dataset as the calling user (doc/ai_toolchain/GENERIC_QUERY.md §66)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from nautobot_read.client import NautobotError
from nautobot_read.queries.custom_fields import list_custom_fields

import service_factory
from core.config import settings
from core.database import SessionLocal
from repositories.device_data_records_repository import DeviceDataRecordRepository
from services.ai_assistant.controller_reader import BudgetExceededError
from services.ai_assistant.dataset_loading.backup_failures import NOTE_PERMISSIONS
from services.ai_assistant.dataset_loading.common import LoadedRows, list_inventory
from services.ai_assistant.dataset_loading.config_backups import (
    BackupSources,
    Checkout,
    load_config_backups,
)
from services.ai_assistant.dataset_loading.device_data import (
    DeviceDataRequest,
    LoadRecords,
    load_device_data,
)
from services.ai_assistant.dataset_loading.devices import load_devices
from services.ai_assistant.dataset_loading.ipam import load_ipam
from services.ai_assistant.dataset_loading.runs import RunSources, load_runs
from services.ai_assistant.inventory_contract import InventoryReader
from services.ai_assistant.inventory_reader import DbInventoryReader
from services.ai_assistant.nautobot_query_reader import (
    DbNautobotQueryReader,
    NautobotAccessError,
    NautobotQueryReader,
)
from services.auth.login_rate_limiter import RateLimitExceededError
from services.auth.rbac_service import RBACService
from services.datasets.config_backups import CONFIG_BACKUPS
from services.datasets.definition import DatasetDef
from services.datasets.device_custom_fields import CustomFields, is_custom
from services.datasets.device_data import (
    DEVICE_DATA,
    KeySeen,
    RecordSeen,
    is_secret_storage_key,
)
from services.datasets.devices import DEVICES, devices_dataset
from services.datasets.ipam import CONTENT_TYPES, IPAM_DATASETS, ipam_dataset
from services.datasets.query import DatasetError
from services.datasets.run_history import load_run_history
from services.datasets.runs import RUNS, RunScope, RunSeen
from services.git.repository_service import GitRepositoryService
from services.git.sync import agit_checkout

RATE_BUCKET = "ai-dataset-query"
# A bound on the storage names read; what is not shareable is dropped before the list is cut.
_KEY_READ_LIMIT = 5000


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

    async def storage_keys(self) -> list[KeySeen]:
        """The storage keys of ``device_data`` with their descriptions. The caller has checked
        the dataset's permissions and switches."""
        ...

    async def load(
        self,
        dataset: str,
        fields: Collection[str],
        names: Collection[str] | None = None,
        ids: Collection[str] | None = None,
        scope: RunScope | None = None,
        keep: Callable[[dict[str, Any]], bool] | None = None,
        narrow: Mapping[str, list[str]] | None = None,
        stored: DeviceDataRequest | None = None,
    ) -> LoadedRows:
        """The rows of ``dataset``; ``fields`` says what the query reads and ``names``, when the
        query is about named devices, which of them (``None`` = all). Raises ``DatasetError``.
        ``ids`` keeps only those devices; ``scope`` narrows the runs of ``runs``; ``keep`` is
        the query's filter (it cuts the rows of ``runs`` and the failure note of
        ``config_backups``); ``narrow`` are Nautobot filters of the IPAM datasets. The caller has
        already checked permissions and switches."""
        ...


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
        load_history: Callable[[RunScope, Collection[str] | None], list[RunSeen]] | None = None,
        check_rate: Callable[[], None] | None = None,
        load_records: LoadRecords | None = None,
        load_keys: Callable[[], list[KeySeen]] | None = None,
    ) -> None:
        self._user_id = user_id
        self._nautobot = nautobot or DbNautobotQueryReader(user_id)
        self._checkout = checkout or (lambda repo: agit_checkout(repo))
        self._load_repositories = load_repositories or self._db_repositories
        self._load_markers = load_markers or self._db_markers
        self._holds = holds or self._db_holds
        self._load_history = load_history or (
            lambda scope, keys: load_run_history(user_id, scope, keys)
        )
        self._check_rate = check_rate or self._rate_limit
        self._load_records = load_records or self._db_records
        self._load_keys = load_keys or self._db_keys
        self.source_id: str | None = None
        self._custom: CustomFields | None = None
        self._object_custom: dict[str, list[dict[str, Any]]] = {}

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

    @staticmethod
    def _db_records(key: str, names: Sequence[str]) -> dict[str, RecordSeen]:
        with SessionLocal() as db:
            return {
                r.device_name: RecordSeen(
                    r.data, _as_utc(r.updated_at), r.description, r.secret_free
                )
                for r in DeviceDataRecordRepository(db).records_by_key(key, names)
            }

    @staticmethod
    def _db_keys() -> list[KeySeen]:
        with SessionLocal() as db:
            repository = DeviceDataRecordRepository(db)
            found = [
                row
                for row in repository.key_summaries(limit=_KEY_READ_LIMIT)
                if not is_secret_storage_key(row[0])
            ]
            texts: dict[str, list[str]] = {}
            for key, description in repository.descriptions_of([k for k, _, _ in found]):
                texts.setdefault(key, []).append(description)
        return [
            KeySeen(key, count, _as_utc(at), tuple(texts.get(key, ()))) for key, count, at in found
        ]

    async def storage_keys(self) -> list[KeySeen]:
        return await asyncio.to_thread(self._load_keys)

    async def held_permissions(self, required: Collection[str]) -> frozenset[str]:
        return await asyncio.to_thread(self._holds, required)

    async def charge(self) -> None:
        await asyncio.to_thread(self._check_rate)

    async def inventory(self) -> InventoryReader:
        await self._context()
        # No username: only the glossary and filter evaluation are used, not saved inventories.
        return DbInventoryReader(self._user_id, "", self.source_id or "")

    async def devices(self) -> list[dict[str, Any]]:
        """Every inventory device as Nautobot returns it; ``DatasetError`` when it cannot be."""
        return await list_inventory(await self._context(), None)

    async def definition(self, dataset: str) -> DatasetDef:
        if dataset == CONFIG_BACKUPS.name:
            return CONFIG_BACKUPS
        if dataset == DEVICE_DATA.name:
            return DEVICE_DATA
        if dataset == RUNS.name:
            return RUNS
        if dataset in IPAM_DATASETS:
            definitions = await self._object_fields(await self._context(), dataset)
            return ipam_dataset(dataset, definitions)
        if dataset != DEVICES.name:
            raise DatasetError(f"Unknown dataset '{dataset}'")
        custom = await self._custom_fields(await self._context())
        return devices_dataset(
            custom.device, device_type=custom.device_type, location=custom.location
        )

    async def _custom_fields(self, ctx: Any) -> CustomFields:
        if self._custom is None:
            self._custom = await _definitions(ctx)
        return self._custom

    async def _object_fields(self, ctx: Any, dataset: str) -> list[dict[str, Any]]:
        if dataset not in self._object_custom:
            try:
                found = await list_custom_fields(ctx, CONTENT_TYPES[dataset])
            except NautobotError as exc:
                raise DatasetError("The custom field definitions could not be read") from exc
            self._object_custom[dataset] = found
        return self._object_custom[dataset]

    async def load(
        self,
        dataset: str,
        fields: Collection[str],
        names: Collection[str] | None = None,
        ids: Collection[str] | None = None,
        scope: RunScope | None = None,
        keep: Callable[[dict[str, Any]], bool] | None = None,
        narrow: Mapping[str, list[str]] | None = None,
        stored: DeviceDataRequest | None = None,
    ) -> LoadedRows:
        if dataset == DEVICE_DATA.name:
            if stored is None:
                raise DatasetError("device_data needs the storage names of the query")
            return await load_device_data(self._context, self._load_records, stored, names, ids)
        if dataset in IPAM_DATASETS:
            ctx = await self._context()
            definitions: list[dict[str, Any]] = []
            if any(is_custom(f) for f in fields):
                definitions = await self._object_fields(ctx, dataset)
            return await load_ipam(
                ctx, self.source_id, dataset, definitions, fields=fields, narrow=narrow or {}
            )
        if dataset == RUNS.name:
            history = RunSources(self._context, self._load_repositories, self._load_history)
            return await load_runs(history, fields, scope or RunScope(), names, ids, keep)
        if dataset == CONFIG_BACKUPS.name:
            may_be_told = NOTE_PERMISSIONS <= await self.held_permissions(NOTE_PERMISSIONS)
            sources = BackupSources(
                self._context,
                self._checkout,
                self._load_repositories,
                self._load_markers,
                self._load_history if may_be_told else None,
            )
            return await load_config_backups(sources, fields, names, ids, keep)
        if dataset != DEVICES.name:
            raise DatasetError(f"Unknown dataset '{dataset}'")
        ctx = await self._context()
        custom = CustomFields()
        if any(is_custom(f) for f in fields):
            custom = await self._custom_fields(ctx)
        return await load_devices(ctx, self.source_id, custom, fields=fields, names=names, ids=ids)

    async def _context(self) -> Any:
        try:
            ctx = await self._nautobot.context()
        except NautobotAccessError as exc:
            raise DatasetError("Nautobot cannot be read (permission or source)") from exc
        except BudgetExceededError as exc:
            raise DatasetError("Too many Nautobot reads; try again shortly") from exc
        self.source_id = getattr(ctx, "source_id", None)
        return ctx


async def _definitions(ctx: Any) -> CustomFields:
    try:
        return CustomFields(
            device=await list_custom_fields(ctx, "dcim.device"),
            device_type=await list_custom_fields(ctx, "dcim.devicetype"),
            location=await list_custom_fields(ctx, "dcim.location"),
        )
    except NautobotError as exc:
        raise DatasetError("The custom field definitions could not be read") from exc


def _as_utc(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)

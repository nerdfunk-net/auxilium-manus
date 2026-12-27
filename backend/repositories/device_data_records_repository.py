from __future__ import annotations

from collections.abc import Iterator, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.models.device_data_records import DeviceDataRecord


class DeviceDataRecordRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def upsert(
        self,
        *,
        device_name: str,
        storage_key: str,
        data: Any,
        description: str | None = None,
        secret_free: bool | None = None,
    ) -> DeviceDataRecord:
        values = {"data": data, "description": description, "secret_free": secret_free}
        try:
            return self._upsert(device_name, storage_key, values)
        except Exception:
            # Any failure leaves the session needing a rollback; the caller keeps using it.
            self.db.rollback()
            raise

    def _upsert(
        self, device_name: str, storage_key: str, values: dict[str, Any]
    ) -> DeviceDataRecord:
        existing = self._get(device_name, storage_key)
        if existing is not None:
            self._overwrite(existing, values)
            self.db.commit()
            self.db.refresh(existing)
            return existing

        record = DeviceDataRecord(device_name=device_name, storage_key=storage_key, **values)
        self.db.add(record)
        try:
            self.db.commit()
        except IntegrityError:
            # Lost a race to a concurrent writer for the same (device_name,
            # storage_key) — retry as an update rather than surfacing a spurious
            # failure to the caller.
            self.db.rollback()
            existing = self._get(device_name, storage_key)
            if existing is None:
                raise
            self._overwrite(existing, values)
            self.db.commit()
            self.db.refresh(existing)
            return existing
        self.db.refresh(record)
        return record

    @staticmethod
    def _overwrite(record: DeviceDataRecord, values: dict[str, Any]) -> None:
        """Replace the data and always move ``updated_at``: an equal JSON value sends no UPDATE
        on its own, so a re-stored identical value would otherwise keep its old date (the
        get-age-of-backup marker relies on ``updated_at`` meaning "last stored")."""
        record.data = values["data"]
        record.description = values["description"]
        record.secret_free = values["secret_free"]
        record.updated_at = func.now()

    def get(self, *, device_name: str, storage_key: str) -> DeviceDataRecord | None:
        return self._get(device_name, storage_key)

    def _get(self, device_name: str, storage_key: str) -> DeviceDataRecord | None:
        return self.db.scalar(
            select(DeviceDataRecord).where(
                DeviceDataRecord.device_name == device_name,
                DeviceDataRecord.storage_key == storage_key,
            )
        )

    # --- dashboard reads (the Stored Data card) ---

    _ROW_COLUMNS = (
        DeviceDataRecord.device_name,
        DeviceDataRecord.data,
        DeviceDataRecord.updated_at,
    )
    _STREAM_BATCH = 500

    def list_storage_keys(self, *, limit: int) -> list[tuple[str, int]]:
        """Storage keys with their record count, by key, at most ``limit`` keys."""
        stmt = (
            select(DeviceDataRecord.storage_key, func.count(DeviceDataRecord.id))
            .group_by(DeviceDataRecord.storage_key)
            .order_by(DeviceDataRecord.storage_key)
            .limit(limit)
        )
        return [(row[0], int(row[1])) for row in self.db.execute(stmt)]

    def count_by_key(self, storage_key: str) -> int:
        stmt = select(func.count(DeviceDataRecord.id)).where(
            DeviceDataRecord.storage_key == storage_key
        )
        return int(self.db.scalar(stmt) or 0)

    def _rows_by_key(self, storage_key: str):
        # Newest first; ix_device_data_records_key_updated serves the filter and the order.
        return (
            select(*self._ROW_COLUMNS)
            .where(DeviceDataRecord.storage_key == storage_key)
            .order_by(DeviceDataRecord.updated_at.desc(), DeviceDataRecord.device_name)
        )

    def list_by_key(self, storage_key: str, *, limit: int) -> list[tuple[str, Any, datetime]]:
        """(device_name, data, updated_at) under one key, newest first, at most ``limit``."""
        stmt = self._rows_by_key(storage_key).limit(limit)
        return [(row[0], row[1], row[2]) for row in self.db.execute(stmt)]

    def updated_at_by_key(
        self, storage_key: str, device_names: Sequence[str]
    ) -> list[tuple[str, datetime]]:
        """(device_name, updated_at) of the named devices under one key; the data is not read."""
        stmt = select(DeviceDataRecord.device_name, DeviceDataRecord.updated_at).where(
            DeviceDataRecord.storage_key == storage_key,
            DeviceDataRecord.device_name.in_(device_names),
        )
        return [(row[0], row[1]) for row in self.db.execute(stmt)]

    def records_by_key(
        self, storage_key: str, device_names: Sequence[str]
    ) -> Sequence[DeviceDataRecord]:
        stmt = select(DeviceDataRecord).where(
            DeviceDataRecord.storage_key == storage_key,
            DeviceDataRecord.device_name.in_(device_names),
        )
        return self.db.scalars(stmt).all()

    def key_summaries(self, *, limit: int) -> list[tuple[str, int, datetime]]:
        """(storage_key, records, last stored) by key; the data is not read."""
        stmt = (
            select(
                DeviceDataRecord.storage_key,
                func.count(DeviceDataRecord.id),
                func.max(DeviceDataRecord.updated_at),
            )
            .group_by(DeviceDataRecord.storage_key)
            .order_by(DeviceDataRecord.storage_key)
            .limit(limit)
        )
        return [(row[0], int(row[1]), row[2]) for row in self.db.execute(stmt)]

    def descriptions_of(self, storage_keys: Sequence[str]) -> list[tuple[str, str]]:
        """The distinct (storage_key, description) pairs of those keys."""
        stmt = (
            select(DeviceDataRecord.storage_key, DeviceDataRecord.description)
            .where(
                DeviceDataRecord.storage_key.in_(storage_keys),
                DeviceDataRecord.description.is_not(None),
            )
            .distinct()
            .order_by(DeviceDataRecord.storage_key, DeviceDataRecord.description)
        )
        return [(row[0], str(row[1])) for row in self.db.execute(stmt)]

    def iter_by_key(self, storage_key: str, *, limit: int) -> Iterator[tuple[str, Any, datetime]]:
        """Like ``list_by_key`` but fetched in batches, so a large key is never held as a list."""
        stmt = self._rows_by_key(storage_key).limit(limit)
        result = self.db.execute(stmt.execution_options(yield_per=self._STREAM_BATCH))
        for row in result:
            yield row[0], row[1], row[2]

    def latest_by_key(self, storage_key: str) -> tuple[str, Any, datetime] | None:
        rows = self.list_by_key(storage_key, limit=1)
        return rows[0] if rows else None

    def row_of_device(
        self, *, device_name: str, storage_key: str
    ) -> tuple[str, Any, datetime] | None:
        record = self._get(device_name, storage_key)
        if record is None:
            return None
        return record.device_name, record.data, record.updated_at

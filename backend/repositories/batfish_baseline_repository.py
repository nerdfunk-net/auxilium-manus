"""Data access for ``batfish_baselines``."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.models.batfish_baselines import BatfishBaseline


class BatfishBaselineRepository:
    def __init__(self, db: Session) -> None:
        self._db = db

    def find(self, source_id: str, network: str) -> BatfishBaseline | None:
        return self._db.scalars(
            select(BatfishBaseline).where(
                BatfishBaseline.source_id == source_id, BatfishBaseline.network == network
            )
        ).first()

    def list_for_source(self, source_id: str) -> list[BatfishBaseline]:
        return list(
            self._db.scalars(select(BatfishBaseline).where(BatfishBaseline.source_id == source_id))
        )

    def snapshot_names(self, network: str) -> list[str]:
        return list(
            self._db.scalars(
                select(BatfishBaseline.snapshot).where(BatfishBaseline.network == network)
            )
        )

    def save(
        self,
        source_id: str,
        network: str,
        snapshot: str,
        *,
        user_id: int | None,
        snapshot_created_at: str | None,
    ) -> None:
        row = self.find(source_id, network)
        if row is None:
            row = BatfishBaseline(source_id=source_id, network=network)
            self._db.add(row)
        row.snapshot = snapshot
        row.snapshot_created_at = snapshot_created_at
        row.set_by_id = user_id
        self._db.commit()

    def delete(self, source_id: str, network: str) -> None:
        row = self.find(source_id, network)
        if row is not None:
            self._db.delete(row)
            self._db.commit()

    def delete_for_source(self, source_id: str) -> None:
        for row in self.list_for_source(source_id):
            self._db.delete(row)
        self._db.commit()

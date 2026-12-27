"""The baseline snapshot of a Batfish network (doc/BATFISH_INTEGRATION.md "Baseline")."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from repositories.batfish_baseline_repository import BatfishBaselineRepository
from services.batfish.snapshot_diff import creation_times


@dataclass(frozen=True)
class BaselineMark:
    snapshot: str
    created_at: str | None = None

    def state(self, entries: Sequence[dict[str, Any]]) -> str:
        """``ok``, ``missing`` or ``replaced`` (same name, other snapshot) in a listing."""
        created = creation_times(entries)
        if self.snapshot not in created:
            return "missing"
        now = created[self.snapshot]
        return "replaced" if self.created_at and now and now != self.created_at else "ok"


class BatfishBaselineService:
    def __init__(self, db: Session) -> None:
        self._repository = BatfishBaselineRepository(db)

    def get(self, source_id: str, network: str) -> BaselineMark | None:
        row = self._repository.find(source_id, network)
        return None if row is None else BaselineMark(row.snapshot, row.snapshot_created_at)

    def by_network(self, source_id: str) -> dict[str, BaselineMark]:
        return {
            row.network: BaselineMark(row.snapshot, row.snapshot_created_at)
            for row in self._repository.list_for_source(source_id)
        }

    def protected_snapshots(self, network: str) -> set[str]:
        """Snapshot names of ``network`` that retention must keep, whatever the source."""
        return set(self._repository.snapshot_names(network))

    def set(
        self,
        source_id: str,
        network: str,
        snapshot: str,
        *,
        user_id: int | None,
        snapshot_created_at: str | None = None,
    ) -> None:
        self._repository.save(
            source_id,
            network,
            snapshot,
            user_id=user_id,
            snapshot_created_at=snapshot_created_at,
        )

    def clear(self, source_id: str, network: str) -> None:
        self._repository.delete(source_id, network)

    def clear_source(self, source_id: str) -> None:
        self._repository.delete_for_source(source_id)

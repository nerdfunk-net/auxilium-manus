from __future__ import annotations

from typing import Any

from sqlalchemy import func, select

from core.models.topology_maps import TopologyMap
from repositories.saved_items import SavedItemRepository
from repositories.updates import apply_updates

_UPDATABLE_FIELDS = frozenset({"name", "description", "folder", "visibility", "content"})


class TopologyMapRepository(SavedItemRepository[TopologyMap]):
    model = TopologyMap

    def lock_writes(self) -> None:
        """Take writers one at a time until the transaction ends, so that the name and version
        checks of one cannot pass before another's write. PostgreSQL only (unit tests: SQLite)."""
        if self.db.get_bind().dialect.name == "postgresql":
            key = func.hashtext(TopologyMap.__tablename__)
            self.db.execute(select(func.pg_advisory_xact_lock(key)))

    def create(self, *, creator_id: int, **fields: Any) -> TopologyMap:
        item = TopologyMap(creator_id=creator_id)
        apply_updates(item, fields, _UPDATABLE_FIELDS)
        self.db.add(item)
        self.db.commit()
        self.db.refresh(item)
        return item

    def update(self, item: TopologyMap, fields: dict[str, Any]) -> TopologyMap:
        apply_updates(item, fields, _UPDATABLE_FIELDS)
        self.db.commit()
        self.db.refresh(item)
        return item

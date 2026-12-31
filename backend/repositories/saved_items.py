"""What the repositories of saved things with folders share (workflows, topology maps).

A model used here has ``id``, ``name``, ``folder``, ``visibility`` and ``creator_id``. Public
items are unique by (name, folder); private ones by (name, folder, creator).
"""

from __future__ import annotations

from typing import Any, ClassVar, cast

from sqlalchemy import CursorResult, Select, or_, select, update
from sqlalchemy.orm import Session

from core.models.users import User


class SavedItemRepository[Item]:
    model: ClassVar[type]

    def __init__(self, db: Session) -> None:
        self.db = db

    def _with_creator(self) -> Select:
        return select(self.model, User.username.label("creator_username")).outerjoin(
            User, self._columns.creator_id == User.id
        )

    @property
    def _columns(self) -> Any:
        return self.model

    def get_by_id(self, item_id: int) -> tuple[Item, str | None] | None:
        row = self.db.execute(self._with_creator().where(self._columns.id == item_id)).first()
        return None if row is None else (row[0], row[1])

    def list_accessible(self, user_id: int, *options: Any) -> list[tuple[Item, str | None]]:
        items = self._columns
        stmt = (
            self._with_creator()
            .where(or_(items.visibility == "public", items.creator_id == user_id))
            .order_by(items.updated_at.desc())
            .options(*options)
        )
        return [(row[0], row[1]) for row in self.db.execute(stmt)]

    def find_id_by_name(
        self,
        *,
        name: str,
        folder: str,
        visibility: str,
        creator_id: int,
        exclude_id: int | None = None,
    ) -> int | None:
        items = self._columns
        stmt = select(items.id).where(
            items.name == name,
            items.folder == (folder or "/"),
            items.visibility == visibility,
        )
        if visibility == "private":
            stmt = stmt.where(items.creator_id == creator_id)
        if exclude_id is not None:
            stmt = stmt.where(items.id != exclude_id)
        row = self.db.execute(stmt).first()
        return row[0] if row else None

    def name_exists(
        self,
        *,
        name: str,
        folder: str,
        visibility: str,
        creator_id: int,
        exclude_id: int | None = None,
    ) -> bool:
        found = self.find_id_by_name(
            name=name,
            folder=folder,
            visibility=visibility,
            creator_id=creator_id,
            exclude_id=exclude_id,
        )
        return found is not None

    def reassign_creator(self, from_user_id: int, to_user_id: int) -> int:
        """Hand a deleted user's items to ``to_user_id``. Executes within the open
        transaction without committing; the caller commits with the user deletion."""
        result = self.db.execute(
            update(self.model)
            .where(self._columns.creator_id == from_user_id)
            .values(creator_id=to_user_id)
        )
        return cast(CursorResult, result).rowcount or 0

    def delete(self, item: Item) -> None:
        self.db.delete(item)
        self.db.commit()

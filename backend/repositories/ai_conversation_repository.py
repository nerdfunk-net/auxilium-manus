from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import CursorResult, delete, func, select, update
from sqlalchemy.orm import Session

from core.models.ai_conversations import AiConversation

_UPDATABLE_FIELDS = frozenset({"title", "messages"})


def _now() -> datetime:
    return datetime.now(UTC)


class AiConversationRepository:
    """Every read and write is scoped to the owning ``user_id``: another user's row is simply
    not found."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def list_for_user(
        self, user_id: int, *, surface: str | None = None, subject_key: str | None = None
    ) -> list[AiConversation]:
        stmt = select(AiConversation).where(AiConversation.user_id == user_id)
        if surface is not None:
            stmt = stmt.where(AiConversation.surface == surface)
        if subject_key is not None:
            stmt = stmt.where(AiConversation.subject_key == subject_key)
        stmt = stmt.order_by(AiConversation.updated_at.desc(), AiConversation.id.desc())
        return list(self.db.scalars(stmt))

    def get_for_user(self, user_id: int, conversation_id: int) -> AiConversation | None:
        stmt = select(AiConversation).where(
            AiConversation.id == conversation_id, AiConversation.user_id == user_id
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def count_for_user(self, user_id: int) -> int:
        stmt = (
            select(func.count())
            .select_from(AiConversation)
            .where(AiConversation.user_id == user_id)
        )
        return int(self.db.execute(stmt).scalar_one())

    def create(
        self,
        user_id: int,
        *,
        surface: str,
        subject_key: str,
        title: str,
        messages: list[dict[str, Any]],
    ) -> AiConversation:
        row = AiConversation(
            user_id=user_id,
            surface=surface,
            subject_key=subject_key,
            title=title,
            messages=messages,
            updated_at=_now(),
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def update_if_unchanged(
        self, row: AiConversation, values: Mapping[str, Any], expected_updated_at: datetime
    ) -> AiConversation | None:
        """Write ``values`` only while the row still has ``expected_updated_at``; else ``None``.

        One compare-and-set statement, so two saves racing from two tabs cannot both pass a check
        made beforehand. ``updated_at`` is set explicitly: ``onupdate`` only fires when a column
        value changes, and a re-save of identical messages should still move the conversation to
        the top of the list. It is the version the client sends back, so it is written from Python
        (microseconds on every dialect; a database ``CURRENT_TIMESTAMP`` can lose them and then
        never compare equal).
        """
        changes = {k: v for k, v in values.items() if k in _UPDATABLE_FIELDS}
        stmt = (
            update(AiConversation)
            .where(AiConversation.id == row.id, AiConversation.updated_at == expected_updated_at)
            .values(**changes, updated_at=_now())
        )
        result = self.db.execute(stmt)
        if (cast(CursorResult, result).rowcount or 0) == 0:
            return None
        self.db.commit()
        self.db.refresh(row)
        return row

    def delete(self, row: AiConversation) -> None:
        self.db.delete(row)
        self.db.commit()

    def purge_older_than(self, cutoff: datetime) -> int:
        result = self.db.execute(delete(AiConversation).where(AiConversation.updated_at < cutoff))
        self.db.commit()
        return int(getattr(result, "rowcount", 0) or 0)

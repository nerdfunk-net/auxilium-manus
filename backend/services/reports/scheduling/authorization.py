"""Whether a user may have a report generated and delivered for them on a schedule."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from repositories.user_repository import UserRepository
from services.reports.access import first_missing_permission, source_permissions


def delivery_permissions(*, email: object, mattermost: object) -> set[tuple[str, str]]:
    """Email needs both mail permissions: ``mail:send`` like the send-mail step and
    ``reports:send`` like sending a snapshot by hand. Mattermost like its notify step."""
    needed = {("reports", "write")}
    if email:
        needed |= {("mail", "send"), ("reports", "send")}
    if mattermost:
        needed.add(("sources.mattermost", "read"))
    return needed


def schedule_denial(
    db: Session,
    user_id: int | None,
    sections: list[dict[str, Any]],
    *,
    email: object,
    mattermost: object,
) -> str | None:
    """Why ``user_id`` may not run such a schedule, or ``None``."""
    user = UserRepository(db).get_by_id(user_id) if user_id else None
    if user is None or not user.is_active:
        return "its creator no longer exists or is inactive"
    needed = delivery_permissions(email=email, mattermost=mattermost)
    missing = first_missing_permission(db, user.id, needed | source_permissions(sections))
    return None if missing is None else f"its creator lacks the permission {missing}"

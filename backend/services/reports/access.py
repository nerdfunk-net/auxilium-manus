"""What generating a report needs from the user it is generated for."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from services.auth.rbac_service import RBACService
from services.reports.sources.registry import SOURCE_PERMISSIONS


def source_permissions(sections: list[dict[str, Any]]) -> set[tuple[str, str]]:
    """The permission of every source with its own permission that the sections read."""
    sources = {(section.get("query") or {}).get("source") for section in sections}
    return {SOURCE_PERMISSIONS[source] for source in sources if source in SOURCE_PERMISSIONS}


def first_missing_permission(db: Session, user_id: int, needed: set[tuple[str, str]]) -> str | None:
    """The first of ``needed`` the user does not hold, as ``resource:action``."""
    rbac = RBACService(db)
    for resource, action in sorted(needed):
        if not rbac.has_permission(user_id, resource, action):
            return f"{resource}:{action}"
    return None

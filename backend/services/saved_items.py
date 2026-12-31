"""Rules shared by saved things with folders (workflows, topology maps): who sees and changes
one, unique names and stale saves."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from core.domain_exceptions import AccessDeniedError, ConflictError


def normalise_folder(folder: str | None) -> str:
    """No folder means the root."""
    return folder or "/"


def assert_can_view(item: Any, user_id: int) -> None:
    if item.visibility == "private" and item.creator_id != user_id:
        raise AccessDeniedError("Access denied")


def may_manage(db: Session, item: Any, user_id: int) -> bool:
    """The creator, or an administrator (the only way to remove a leaver's item, S2-11)."""
    if item.creator_id == user_id:
        return True
    from services.auth.rbac_service import RBACService

    return RBACService(db).has_role(user_id, "admin")


def overwritable_id(db: Session, repo: Any, item_id: int, user_id: int) -> int | None:
    """The id to offer for overwriting: only of an item the user may change."""
    found = repo.get_by_id(item_id)
    if found is None or not may_manage(db, found[0], user_id):
        return None
    return item_id


def name_taken_message(noun: str, name: str, folder: str, visibility: str) -> str:
    if visibility == "public":
        return f'A public {noun} named "{name}" already exists in folder "{folder}".'
    return f'You already have a private {noun} named "{name}" in folder "{folder}".'


def assert_identity_free(repo: Any, noun: str, item: Any, fields: dict[str, Any]) -> None:
    """Refuse an update that moves an item onto another one's name, folder and visibility.

    Only a change is checked: a row that already shares its identity with another (a legacy
    ``""`` folder read as ``/``) can still be edited without touching the identity.
    """
    if not {"name", "folder", "visibility"} & fields.keys():
        return
    current = (item.name, normalise_folder(item.folder), item.visibility)
    target = (
        fields.get("name", item.name),
        normalise_folder(fields.get("folder", item.folder)),
        fields.get("visibility", item.visibility),
    )
    if target == current:
        return
    name, folder, visibility = target
    if repo.name_exists(
        name=name,
        folder=folder,
        visibility=visibility,
        creator_id=item.creator_id,
        exclude_id=item.id,
    ):
        raise ConflictError(f'A {noun} named "{name}" already exists in folder "{folder}".')


def as_utc(value: datetime) -> datetime:
    """A timezone-aware UTC instant (a naive value, as SQLite returns, is taken as UTC)."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def assert_not_stale(noun: str, item: Any, expected: datetime | None) -> None:
    if expected is not None and as_utc(item.updated_at) != as_utc(expected):
        raise ConflictError(f"The {noun} was changed by someone else after you opened it")

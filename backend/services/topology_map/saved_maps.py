"""Saved topology maps: create, read, change and delete (doc/TOPOLOGY_MAP.md)."""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session, defer

from core.domain_exceptions import AccessDeniedError, ConflictError, NotFoundError
from core.models.topology_maps import TopologyMap
from models.topology_maps import (
    MapContent,
    NameCheckResponse,
    TopologyMapCreate,
    TopologyMapListResponse,
    TopologyMapResponse,
    TopologyMapSummary,
    TopologyMapUpdate,
)
from repositories.topology_map_repository import TopologyMapRepository
from services import saved_items

logger = logging.getLogger(__name__)

_NOUN = "map"


def _summary(item: TopologyMap, creator_username: str | None) -> TopologyMapSummary:
    return TopologyMapSummary(
        id=item.id,
        name=item.name,
        creator_id=item.creator_id,
        creator_username=creator_username,
        description=item.description,
        folder=item.folder,
        visibility=item.visibility,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _response(item: TopologyMap, creator_username: str | None) -> TopologyMapResponse:
    return TopologyMapResponse(
        **_summary(item, creator_username).model_dump(),
        content=MapContent.model_validate(item.content),
    )


class SavedMapService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = TopologyMapRepository(db)

    def list(self, user_id: int) -> TopologyMapListResponse:
        rows = self.repo.list_accessible(user_id, defer(TopologyMap.content))
        return TopologyMapListResponse(maps=[_summary(item, name) for item, name in rows])

    def _load(self, map_id: int) -> tuple[TopologyMap, str | None]:
        found = self.repo.get_by_id(map_id)
        if found is None:
            raise NotFoundError("Map not found")
        return found

    def _load_managed(self, map_id: int, user_id: int) -> tuple[TopologyMap, str | None]:
        item, creator_username = self._load(map_id)
        if not saved_items.may_manage(self.db, item, user_id):
            if item.visibility == "private":
                raise NotFoundError("Map not found")
            raise AccessDeniedError("Access denied")
        return item, creator_username

    def get(self, map_id: int, user_id: int) -> TopologyMapResponse:
        item, creator_username = self._load(map_id)
        if item.visibility == "private" and item.creator_id != user_id:
            # As if it did not exist: a private map's id tells nothing.
            raise NotFoundError("Map not found")
        return _response(item, creator_username)

    def create(self, data: TopologyMapCreate, user_id: int) -> TopologyMapResponse:
        folder = saved_items.normalise_folder(data.folder)
        self.repo.lock_writes()
        check = self.check_name(
            name=data.name, folder=folder, visibility=data.visibility, user_id=user_id
        )
        if not check.available:
            raise ConflictError(check.message or "This name is not available.")
        item = self.repo.create(
            creator_id=user_id,
            name=data.name,
            description=data.description,
            folder=folder,
            visibility=data.visibility,
            content=data.content.model_dump(mode="json"),
        )
        logger.info("Topology map created id=%s user_id=%s", item.id, user_id)
        return _response(*self._load(item.id))

    def update(self, map_id: int, data: TopologyMapUpdate, user_id: int) -> TopologyMapResponse:
        self.repo.lock_writes()
        item, creator_username = self._load_managed(map_id, user_id)
        fields = data.model_dump(mode="json", exclude_unset=True, exclude={"expected_updated_at"})
        if "folder" in fields:
            fields["folder"] = saved_items.normalise_folder(fields["folder"])
        saved_items.assert_identity_free(self.repo, _NOUN, item, fields)
        saved_items.assert_not_stale(_NOUN, item, data.expected_updated_at)
        item = self.repo.update(item, fields)
        logger.info("Topology map updated id=%s user_id=%s", item.id, user_id)
        return _response(item, creator_username)

    def delete(self, map_id: int, user_id: int) -> None:
        item, _ = self._load_managed(map_id, user_id)
        self.repo.delete(item)
        logger.info("Topology map deleted id=%s user_id=%s", map_id, user_id)

    def check_name(
        self, *, name: str, folder: str, visibility: str, user_id: int
    ) -> NameCheckResponse:
        folder = saved_items.normalise_folder(folder)
        existing = self.repo.find_id_by_name(
            name=name, folder=folder, visibility=visibility, creator_id=user_id
        )
        if existing is None:
            return NameCheckResponse(available=True)
        return NameCheckResponse(
            available=False,
            message=saved_items.name_taken_message(_NOUN, name, folder, visibility),
            existing_id=saved_items.overwritable_id(self.db, self.repo, existing, user_id),
        )

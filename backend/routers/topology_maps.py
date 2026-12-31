"""Saved topology maps (doc/TOPOLOGY_MAP.md).

A map holds what was read from Nautobot and devices, so every route also needs
``sources.nautobot:read``, like drawing one.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from core.auth import get_current_user, require_permission
from core.database import get_db
from core.models.users import User
from core.rate_limit import rate_limited
from models.topology_maps import (
    NameCheckResponse,
    TopologyMapCreate,
    TopologyMapListResponse,
    TopologyMapResponse,
    TopologyMapUpdate,
    Visibility,
)
from services.topology_map.saved_maps import SavedMapService

router = APIRouter(
    prefix="/topology-map/maps",
    tags=["topology-map"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_permission("sources.nautobot", "read")),
    ],
)

_SAVE_BUDGET = rate_limited("topology-map-save", attempts=60, window_seconds=60)
_READ = Depends(require_permission("topology_maps", "read"))
_WRITE = Depends(require_permission("topology_maps", "write"))
_DELETE = Depends(require_permission("topology_maps", "delete"))


def _service(db: Session = Depends(get_db)) -> SavedMapService:
    return SavedMapService(db)


@router.get("", response_model=TopologyMapListResponse, dependencies=[_READ])
def list_maps(
    current_user: User = Depends(get_current_user),
    service: SavedMapService = Depends(_service),
) -> TopologyMapListResponse:
    return service.list(current_user.id)


@router.get("/check-name", response_model=NameCheckResponse, dependencies=[_READ])
def check_name(
    name: str = Query(min_length=1, max_length=255),
    folder: str = Query(default="/", max_length=500),
    visibility: Visibility = "private",
    current_user: User = Depends(get_current_user),
    service: SavedMapService = Depends(_service),
) -> NameCheckResponse:
    return service.check_name(
        name=name, folder=folder, visibility=visibility, user_id=current_user.id
    )


@router.get("/{map_id}", response_model=TopologyMapResponse, dependencies=[_READ])
def get_map(
    map_id: int,
    current_user: User = Depends(get_current_user),
    service: SavedMapService = Depends(_service),
) -> TopologyMapResponse:
    return service.get(map_id, current_user.id)


@router.post(
    "",
    response_model=TopologyMapResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[_WRITE, Depends(_SAVE_BUDGET)],
)
def create_map(
    body: TopologyMapCreate,
    current_user: User = Depends(get_current_user),
    service: SavedMapService = Depends(_service),
) -> TopologyMapResponse:
    return service.create(body, current_user.id)


@router.put(
    "/{map_id}",
    response_model=TopologyMapResponse,
    dependencies=[_WRITE, Depends(_SAVE_BUDGET)],
)
def update_map(
    map_id: int,
    body: TopologyMapUpdate,
    current_user: User = Depends(get_current_user),
    service: SavedMapService = Depends(_service),
) -> TopologyMapResponse:
    return service.update(map_id, body, current_user.id)


@router.delete("/{map_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[_DELETE])
def delete_map(
    map_id: int,
    current_user: User = Depends(get_current_user),
    service: SavedMapService = Depends(_service),
) -> None:
    service.delete(map_id, current_user.id)

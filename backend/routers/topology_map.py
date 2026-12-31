"""Topology Map: the neighbours of chosen devices, drawn (doc/TOPOLOGY_MAP.md)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable

from fastapi import APIRouter, Depends, HTTPException, status

from core.auth import get_current_user, require_permission
from core.domain_exceptions import DomainError
from core.models.users import User
from core.rate_limit import rate_limited
from core.safe_http_errors import raise_internal_server_error
from models.topology_map import (
    DiagramRequest,
    DiagramResponse,
    LiveNeighborsRequest,
    NautobotNeighborsRequest,
    NeighborsResponse,
)
from services.ai_assistant.device_access import DeviceAccessDeniedError, DeviceAccessError
from services.ai_assistant.nautobot_query_reader import NautobotAccessError
from services.topology_map import neighbors
from services.topology_map.diagram import build_diagram

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/topology-map",
    tags=["topology-map"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_permission("sources.nautobot", "read")),
    ],
)

# A live read opens an SSH session; a Nautobot read pages through a device's cables.
_LIVE_BUDGET = rate_limited("topology-map-live", attempts=20, window_seconds=60)
_READ_BUDGET = rate_limited("topology-map-read", attempts=60, window_seconds=60)
_DRAW_BUDGET = rate_limited("topology-map-draw", attempts=120, window_seconds=60)


async def _answer(read: Awaitable[NeighborsResponse]) -> NeighborsResponse:
    try:
        return await read
    except DomainError:
        raise
    except DeviceAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except NautobotAccessError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This Nautobot source cannot be read",
        ) from exc
    except (DeviceAccessError, neighbors.TopologyMapError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to read the neighbours: ", exc)


@router.post(
    "/neighbors/nautobot",
    response_model=NeighborsResponse,
    dependencies=[Depends(_READ_BUDGET)],
)
async def read_from_nautobot(
    payload: NautobotNeighborsRequest, current_user: User = Depends(get_current_user)
) -> NeighborsResponse:
    return await _answer(
        neighbors.nautobot_neighbors(
            payload,
            resolver=neighbors.build_resolver(current_user.id, payload.source_id),
            reader=neighbors.build_reader(current_user.id, payload.source_id),
        )
    )


@router.post(
    "/neighbors/live",
    response_model=NeighborsResponse,
    dependencies=[
        Depends(require_permission("netmiko", "execute")),
        Depends(_LIVE_BUDGET),
    ],
)
async def read_from_device(
    payload: LiveNeighborsRequest, current_user: User = Depends(get_current_user)
) -> NeighborsResponse:
    return await _answer(
        neighbors.live_neighbors(
            payload,
            user_id=current_user.id,
            resolver=neighbors.build_resolver(current_user.id, payload.source_id),
            runner=neighbors.build_runner(),
        )
    )


@router.post("/diagram", response_model=DiagramResponse, dependencies=[Depends(_DRAW_BUDGET)])
async def draw_map(payload: DiagramRequest) -> DiagramResponse:
    try:
        # CPU work that grows with the request: off the event loop, so other requests go on.
        return await asyncio.to_thread(build_diagram, payload)
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to draw the topology map: ", exc)

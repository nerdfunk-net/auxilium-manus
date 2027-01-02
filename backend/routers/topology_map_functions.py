"""The device function rules of the Topology Map auto layout (doc/TOPOLOGY_MAP.md).

Reading needs what reading a map needs; changing the rules, which hold for everyone, also
``settings:write``.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from nautobot_read.errors import EXPECTED_ERRORS
from sqlalchemy.orm import Session

from core.auth import get_current_user, require_permission
from core.database import get_db
from core.models.users import User
from core.rate_limit import rate_limited
from core.safe_http_errors import raise_internal_server_error
from models.topology_map_functions import (
    DeviceFunctionSettings,
    ResolveRequest,
    ResolveResponse,
)
from services.ai_assistant.nautobot_query_reader import NautobotAccessError
from services.topology_map import function_resolver
from services.topology_map.device_functions import DeviceFunctionService

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/topology-map/device-functions",
    tags=["topology-map"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_permission("sources.nautobot", "read")),
        Depends(require_permission("topology_maps", "read")),
    ],
)


def _service(db: Session = Depends(get_db)) -> DeviceFunctionService:
    return DeviceFunctionService(db)


@router.get("", response_model=DeviceFunctionSettings)
def get_rules(
    service: DeviceFunctionService = Depends(_service),
) -> DeviceFunctionSettings:
    return service.get()


@router.put(
    "",
    response_model=DeviceFunctionSettings,
    dependencies=[
        Depends(require_permission("settings", "write")),
        Depends(rate_limited("topology-map-save", attempts=60, window_seconds=60)),
    ],
)
def save_rules(
    body: DeviceFunctionSettings,
    service: DeviceFunctionService = Depends(_service),
) -> DeviceFunctionSettings:
    return service.save(body)


@router.post(
    "/resolve",
    response_model=ResolveResponse,
    dependencies=[Depends(rate_limited("topology-map-functions", attempts=60, window_seconds=60))],
)
async def resolve(
    body: ResolveRequest,
    current_user: User = Depends(get_current_user),
    service: DeviceFunctionService = Depends(_service),
) -> ResolveResponse:
    """The function of each device, by the saved rules."""
    try:
        return await function_resolver.resolve_functions(
            service.get(),
            body.devices,
            function_resolver.build_loader(current_user.id, body.source_id),
        )
    except NautobotAccessError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This Nautobot source cannot be read",
        ) from exc
    except (function_resolver.FunctionRuleError, *EXPECTED_ERRORS) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to resolve the device functions: ", exc)

"""Config Map: a device's backed-up config as a tree (doc/CONFIG_MAP.md)."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from core.auth import get_current_user, require_all_permissions
from core.models.users import User
from core.rate_limit import rate_limited
from core.safe_http_errors import raise_internal_server_error
from models.config_map import ConfigMapRepositories, ConfigMapResponse
from services.ai_assistant.config_backup import (
    ConfigBackupDeniedError,
    ConfigBackupError,
    ConfigKind,
)
from services.config_map import service

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/config-map",
    tags=["config-map"],
    dependencies=[
        Depends(get_current_user),
        Depends(require_all_permissions([("git.files", "read"), ("sources.nautobot", "read")])),
    ],
)

# Each call may pull a repository and ask Nautobot.
_READ_BUDGET = rate_limited("config-map", attempts=20, window_seconds=60)

SourceId = Annotated[str, Query(min_length=1, max_length=64)]


def _refused(exc: ConfigBackupError) -> HTTPException:
    code = (
        status.HTTP_403_FORBIDDEN
        if isinstance(exc, ConfigBackupDeniedError)
        else status.HTTP_400_BAD_REQUEST
    )
    return HTTPException(status_code=code, detail=str(exc))


@router.get("/repositories", response_model=ConfigMapRepositories)
async def get_repositories(
    source_id: SourceId, current_user: User = Depends(get_current_user)
) -> ConfigMapRepositories:
    try:
        return await service.list_repositories(service.build_reader(current_user.id, source_id))
    except ConfigBackupError as exc:
        raise _refused(exc) from exc
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to list config repositories: ", exc)


@router.get("", response_model=ConfigMapResponse, dependencies=[Depends(_READ_BUDGET)])
async def get_config_map(
    source_id: SourceId,
    device_name: Annotated[str, Query(min_length=1, max_length=255)],
    kind: ConfigKind = "running",
    repository: Annotated[str | None, Query(max_length=255)] = None,
    current_user: User = Depends(get_current_user),
) -> ConfigMapResponse:
    reader = service.build_reader(current_user.id, source_id)
    try:
        return await service.read_config_map(reader, device_name, kind, repository)
    except ConfigBackupError as exc:
        raise _refused(exc) from exc
    except Exception as exc:
        raise_internal_server_error(logger, "Failed to build the config map: ", exc)

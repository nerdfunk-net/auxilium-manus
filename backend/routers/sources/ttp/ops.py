"""TTP shim connectivity check and the template names a step can choose from."""

from __future__ import annotations

import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, status

from core.auth import require_permission
from core.rate_limit import rate_limited
from core.safe_urls import UnsafeURLError
from dependencies import get_ttp_source_config_service
from models.ttp import (
    TtpTemplateListResponse,
    TtpTestConnectionRequest,
    TtpTestConnectionResponse,
)
from services.credentials.source_credentials import SourceCredentialError
from services.parsing.templates_repository import CustomTemplatesError
from services.parsing.ttp_template_files import list_ttp_templates
from services.ttp.client import TtpShimClient
from services.ttp.credentials import TtpCredentials
from services.ttp.errors import TtpError, TtpValidationError
from services.ttp.source_config_service import TtpSourceConfigService, TtpSourceNotFoundError

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/sources/ttp",
    tags=["sources-ttp"],
    dependencies=[Depends(require_permission("sources.ttp", "read"))],
)


def _resolve_credentials(
    request: TtpTestConnectionRequest, config: TtpSourceConfigService
) -> TtpCredentials:
    try:
        if request.source_id:
            return config.resolve_credentials(request.source_id)
        return config.resolve_inline_credentials(
            url=request.url or "",
            credential_id=int(request.credential_id or 0),
            verify_ssl=request.verify_ssl,
            timeout=request.timeout,
        )
    except TtpSourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (TtpValidationError, UnsafeURLError, SourceCredentialError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post(
    "/test-connection",
    response_model=TtpTestConnectionResponse,
    dependencies=[
        Depends(require_permission("sources.ttp", "write")),
        Depends(rate_limited("ttp-test-connection", attempts=10, window_seconds=60)),
    ],
)
async def test_connection(
    request: TtpTestConnectionRequest,
    config: TtpSourceConfigService = Depends(get_ttp_source_config_service),
) -> TtpTestConnectionResponse:
    credentials = _resolve_credentials(request, config)
    try:
        async with TtpShimClient(credentials) as client:
            info = await client.info()
    except TtpError as exc:
        error_id = uuid.uuid4()
        logger.warning("TTP shim check failed (error_id=%s): %s", error_id, exc)
        reason = "rejected the token" if exc.http_status == 401 else "is not reachable"
        return TtpTestConnectionResponse(
            success=False, message=f"TTP shim {reason} (ref: {error_id})."
        )
    version = str(info.get("ttp_version", "unknown"))[:40]
    return TtpTestConnectionResponse(success=True, message=f"Connection successful (TTP {version})")


# Two segments on purpose: "/templates" alone would be caught by "/{source_id}" of the CRUD router.
@router.get(
    "/templates/list",
    response_model=TtpTemplateListResponse,
    dependencies=[Depends(rate_limited("ttp-templates", attempts=60, window_seconds=60))],
)
async def templates() -> TtpTemplateListResponse:
    """File names only: the template text never leaves the server through this API."""
    try:
        names = await asyncio.to_thread(list_ttp_templates)
    except CustomTemplatesError as exc:
        return TtpTemplateListResponse(templates=[], problem=str(exc))
    return TtpTemplateListResponse(templates=names)

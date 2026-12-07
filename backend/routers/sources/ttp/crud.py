"""CRUD for configured TTP shim sources (connection settings + credential)."""

from __future__ import annotations

import logging

from dependencies import get_ttp_source_config_service
from models.ttp import (
    TtpSourceCreateRequest,
    TtpSourceListResponse,
    TtpSourceResponse,
    TtpSourceUpdateRequest,
)
from routers.source_crud_factory import build_source_crud_router
from services.ttp.errors import TtpValidationError
from services.ttp.source_config_service import (
    TtpSourceConflictError,
    TtpSourceNotFoundError,
)

logger = logging.getLogger(__name__)

router = build_source_crud_router(
    source_type="ttp",
    display_name="TTP",
    permission_resource="sources.ttp",
    tag="sources-ttp",
    service_dependency=get_ttp_source_config_service,
    create_model=TtpSourceCreateRequest,
    update_model=TtpSourceUpdateRequest,
    response_model=TtpSourceResponse,
    list_response_model=TtpSourceListResponse,
    not_found_error=TtpSourceNotFoundError,
    conflict_error=TtpSourceConflictError,
    validation_errors=(TtpValidationError,),
    create_kwargs=lambda r: {
        "source_id": r.source_id,
        "url": r.url,
        "credential_id": r.credential_id,
        "verify_ssl": r.verify_ssl,
        "timeout": r.timeout,
    },
    update_kwargs=lambda r: {
        "url": r.url,
        "credential_id": r.credential_id,
        "verify_ssl": r.verify_ssl,
        "timeout": r.timeout,
    },
)

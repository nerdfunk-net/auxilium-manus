"""What every Ask the Net / assistant route shares: the operator switch, the use permission, the
settings service and the mapping of assistant errors to HTTP (also used by ``ai_conversations``
and ``ai_glossary``)."""

from __future__ import annotations

import asyncio
from typing import NoReturn

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from core.auth import get_current_user, require_permission
from core.config import settings
from core.database import get_db
from core.models.users import User
from services.ai_assistant.exceptions import (
    AiAssistantDisabledError,
    AiAssistantError,
    AiAssistantNotConfiguredError,
    AiSettingsValidationError,
)
from services.ai_assistant.settings_service import AiSettingsService

USE = Depends(require_permission("ai_assistant", "use"))


def require_operator_enabled() -> None:
    """The operator switch (``AI_ASSISTANT_ENABLED``): while it is off the assistant routes
    do not exist (404). ``/ai/status`` stays up and reports ``operator_disabled`` so the UI can
    explain why."""
    if not settings.ai_assistant_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")


OPERATOR = Depends(require_operator_enabled)

_STATUS_FOR_ERROR: dict[type[AiAssistantError], int] = {
    AiAssistantDisabledError: status.HTTP_403_FORBIDDEN,
    AiAssistantNotConfiguredError: status.HTTP_409_CONFLICT,
    AiSettingsValidationError: status.HTTP_422_UNPROCESSABLE_CONTENT,
}


def get_ai_settings_service(db: Session = Depends(get_db)) -> AiSettingsService:
    return AiSettingsService.from_session(db)


async def require_assistant_enabled(
    current_user: User = Depends(get_current_user),
    service: AiSettingsService = Depends(get_ai_settings_service),
) -> None:
    """The user's own switch (and a usable configuration), checked again on a confirm route.

    A signed confirmation lives for ten minutes and an old handle for hours; neither may outlive
    the user switching the assistant off, or the operator disallowing the provider (D2-b). The
    chat route and the device-command confirmation get the same check from
    ``require_runtime_config``.
    """
    try:
        await asyncio.to_thread(service.require_runtime_config, current_user.id)
    except AiAssistantError as exc:
        raise_http(exc)


ASSISTANT_ENABLED = Depends(require_assistant_enabled)


def raise_http(
    exc: AiAssistantError,
    status_for_error: dict[type[AiAssistantError], int] = _STATUS_FOR_ERROR,
) -> NoReturn:
    code = status_for_error.get(type(exc), status.HTTP_400_BAD_REQUEST)
    raise HTTPException(status_code=code, detail={"code": exc.code, "message": str(exc)}) from exc

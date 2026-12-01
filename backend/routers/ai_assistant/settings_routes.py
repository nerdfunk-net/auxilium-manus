"""Assistant status, the user's own settings, the connection test and the admin proxy settings.

``GET /ai/status`` is open to any signed-in user; ``POST /ai/settings/test`` works while the
assistant is off (see the package docstring).
"""

from __future__ import annotations

import asyncio

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from core.auth import get_current_user, require_role
from core.database import get_db
from core.models.users import User
from core.rate_limit import rate_limited
from models.ai_assistant import (
    AiProxySettingsResponse,
    AiProxySettingsUpdate,
    AiStatusResponse,
    UserAiSettingsResponse,
    UserAiSettingsUpdate,
)
from routers.ai_assistant.api import router
from routers.ai_assistant.deps import OPERATOR, USE, get_ai_settings_service, raise_http
from services.ai_assistant.chat_service import check_connection
from services.ai_assistant.exceptions import AiAssistantError
from services.ai_assistant.proxy_settings_service import AiProxySettingsService
from services.ai_assistant.settings_service import AiSettingsService
from services.auth.rbac_service import RBACService

# The test is a cheap probe but still spends the user's own quota, so it gets a small budget.
_TEST_BUDGET = rate_limited("ai-test", attempts=6, window_seconds=60)
# Saving resolves the custom server URL's DNS name, so it is bounded too.
_SETTINGS_BUDGET = rate_limited("ai-settings", attempts=20, window_seconds=60)


@router.get("/status", response_model=AiStatusResponse)
def get_status(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: AiSettingsService = Depends(get_ai_settings_service),
) -> AiStatusResponse:
    allowed = RBACService(db).has_permission(current_user.id, "ai_assistant", "use")
    return service.status(current_user.id, has_permission=allowed)


@router.get("/settings", response_model=UserAiSettingsResponse, dependencies=[OPERATOR, USE])
def get_settings(
    current_user: User = Depends(get_current_user),
    service: AiSettingsService = Depends(get_ai_settings_service),
) -> UserAiSettingsResponse:
    return service.get(current_user.id)


@router.patch(
    "/settings",
    response_model=UserAiSettingsResponse,
    dependencies=[OPERATOR, USE, Depends(_SETTINGS_BUDGET)],
)
def update_settings(
    body: UserAiSettingsUpdate,
    current_user: User = Depends(get_current_user),
    service: AiSettingsService = Depends(get_ai_settings_service),
    db: Session = Depends(get_db),
) -> UserAiSettingsResponse:
    # A custom endpoint makes the backend send requests to an address the user chose, inside the
    # internal network. Like the other outbound source settings (auth.md P3) that is admin-only.
    if body.base_url and not RBACService(db).has_role(current_user.id, "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "ai_base_url_admin_only",
                "message": "Only an administrator can set a custom server URL",
            },
        )
    try:
        return service.update(current_user.id, body)
    except AiAssistantError as exc:
        raise_http(exc)


# The proxy decides where every user's prompts and API keys travel, so it is admin-only (auth.md P3)
# and global. It is exercised by ``POST /ai/settings/test``, which now goes through it.
_ADMIN = Depends(require_role("admin"))


@router.get("/proxy", response_model=AiProxySettingsResponse, dependencies=[OPERATOR, _ADMIN])
def get_proxy_settings(db: Session = Depends(get_db)) -> AiProxySettingsResponse:
    return AiProxySettingsService(db).get()


@router.put(
    "/proxy",
    response_model=AiProxySettingsResponse,
    dependencies=[OPERATOR, _ADMIN, Depends(_SETTINGS_BUDGET)],
)
def update_proxy_settings(
    body: AiProxySettingsUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AiProxySettingsResponse:
    try:
        return AiProxySettingsService(db).update(body, actor_user_id=current_user.id)
    except AiAssistantError as exc:
        raise_http(exc)


@router.post("/settings/test", dependencies=[OPERATOR, USE, Depends(_TEST_BUDGET)])
async def test_settings(
    current_user: User = Depends(get_current_user),
    service: AiSettingsService = Depends(get_ai_settings_service),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    try:
        # Blocking DB read + key decryption: keep it off the event loop.
        config = await asyncio.to_thread(
            service.require_runtime_config, current_user.id, require_enabled=False
        )
    except AiAssistantError as exc:
        raise_http(exc)
    finally:
        # Hand the pooled connection back before the (slow) provider call; get_db would
        # otherwise only release it after the response.
        db.close()
    return await check_connection(config)

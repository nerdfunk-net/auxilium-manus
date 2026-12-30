"""Downloads of the caller's own stored results: parsed rows, config text, file comparison."""

from __future__ import annotations

import asyncio

from fastapi import Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from core.auth import get_current_user
from core.database import get_db
from core.models.users import User
from core.rate_limit import rate_limited
from models.ai_assistant import (
    CompareResultResponse,
    ConfigTextResponse,
    ParsedRowsResponse,
    PortPanelResponse,
    TopologyResponse,
)
from routers.ai_assistant.api import router
from routers.ai_assistant.deps import (
    ASSISTANT_ENABLED,
    OPERATOR,
    USE,
    get_ai_settings_service,
    raise_http,
)
from services.ai_assistant.audit import log_config_download, log_file_compare_view
from services.ai_assistant.exceptions import AiAssistantError
from services.ai_assistant.parse_service import PARSED_KIND
from services.ai_assistant.results.factory import get_result_store
from services.ai_assistant.results.store import (
    ResultStore,
    ResultStoreUnavailableError,
    StoredResult,
)
from services.ai_assistant.run_reader import DbRunReader, RunAccessError
from services.ai_assistant.settings_service import AiSettingsService
from services.ai_assistant.tools.config_backup_tools import HANDLE_KIND as CONFIG_BACKUP_KIND
from services.ai_assistant.tools.file_compare_tools import COMPARE_KIND
from services.ai_assistant.tools.port_panel_tools import PANEL_KIND
from services.ai_assistant.tools.topology_tools import TOPOLOGY_KIND
from services.auth.rbac_service import RBACService

_RESULT_ROWS_BUDGET = rate_limited("ai-result-rows", attempts=30, window_seconds=60)


async def _own_content_result(
    handle: str, user: User, store: ResultStore, service: AiSettingsService
) -> StoredResult | None:
    """The caller's own stored result, or ``None`` (unknown, expired, malformed or not theirs).

    The content opt-in is checked on every call, like the assistant's own reads, so switching
    sharing off stops a download too; so is every other class the result was stored under
    (AT4-01). The caller still checks the kind of the result.
    """
    try:
        config = await asyncio.to_thread(service.require_runtime_config, user.id)
    except AiAssistantError as exc:
        raise_http(exc)
    if not config.sharing.content:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "content_sharing_off",
                "message": "Sharing run and device content with the assistant is switched off.",
            },
        )
    try:
        stored = await store.get(user.id, handle)
    except ResultStoreUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "result_store_unavailable",
                "message": "Stored results are unavailable",
            },
        ) from exc
    if stored is not None and not stored.allowed_by(config.sharing):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "data_sharing_off",
                "message": "A data-sharing switch this result needs is switched off.",
            },
        )
    return stored


async def _require_recorded_permissions(stored: StoredResult, user: User, db: Session) -> None:
    """The permissions the result was produced under, held now (D2-a): a role that lost one stops
    a handle that is still alive, on every download route alike."""
    if not stored.permissions:
        return
    rbac = RBACService(db)
    held = await asyncio.to_thread(
        lambda: all(rbac.has_permission(user.id, *p.split(":", 1)) for p in stored.permissions)
    )
    if not held:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "result_access_denied",
                "message": "You no longer have the access this result was read with.",
            },
        )


def _result_not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail={"code": "result_not_found", "message": "Unknown or expired result"},
    )


@router.get(
    "/results/{handle}/rows",
    response_model=ParsedRowsResponse,
    dependencies=[OPERATOR, USE, Depends(_RESULT_ROWS_BUDGET)],
)
async def get_parsed_rows(
    handle: str,
    response: Response,
    current_user: User = Depends(get_current_user),
    store: ResultStore = Depends(get_result_store),
    service: AiSettingsService = Depends(get_ai_settings_service),
    db: Session = Depends(get_db),
) -> ParsedRowsResponse:
    """The full rows of a parsed device output, for a download (doc/AI_TOOL_CHAIN.md §43).

    Only the caller's own ``parsed_output`` handles resolve (a raw output, another user's handle
    and an expired one are all the same 404).
    """
    stored = await _own_content_result(handle, current_user, store, service)
    if stored is None or stored.kind != PARSED_KIND or stored.rows is None:
        raise _result_not_found()
    await _require_recorded_permissions(stored, current_user, db)
    response.headers["Cache-Control"] = "no-store"
    meta = stored.meta or {}
    return ParsedRowsResponse(parser=str(meta.get("parser", "")), rows=stored.rows)


@router.get(
    "/results/{handle}/text",
    response_model=ConfigTextResponse,
    dependencies=[OPERATOR, USE, Depends(_RESULT_ROWS_BUDGET)],
)
async def get_config_text(
    handle: str,
    response: Response,
    current_user: User = Depends(get_current_user),
    store: ResultStore = Depends(get_result_store),
    service: AiSettingsService = Depends(get_ai_settings_service),
    db: Session = Depends(get_db),
) -> ConfigTextResponse:
    """The redacted text of a backed-up config, for a download (doc/AI_TOOL_CHAIN.md §30).

    Only the caller's own ``config_backup`` handles resolve; anything else is the same 404. The
    right to read config files is checked again (as ``get_config_backup`` does), so revoking it
    stops a handle that is still alive, and every download is logged (ids, never content).
    """
    stored = await _own_content_result(handle, current_user, store, service)
    if stored is None or stored.kind != CONFIG_BACKUP_KIND or stored.text is None:
        raise _result_not_found()
    await _require_recorded_permissions(stored, current_user, db)
    if not await asyncio.to_thread(
        RBACService(db).has_permission, current_user.id, "git.files", "read"
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "config_access_denied",
                "message": "You no longer have access to configuration backups.",
            },
        )
    # The redacted configuration must not sit in the browser's HTTP cache.
    response.headers["Cache-Control"] = "no-store"
    meta = stored.meta or {}
    log_config_download(user_id=current_user.id, device=str(meta.get("device", "")), handle=handle)
    committed_at = meta.get("committed_at")
    return ConfigTextResponse(
        device=str(meta.get("device", "")),
        kind=str(meta.get("kind", "")),
        committed_at=committed_at if isinstance(committed_at, str) else None,
        text=stored.text,
    )


@router.get(
    "/results/{handle}/compare",
    response_model=CompareResultResponse,
    dependencies=[OPERATOR, USE, ASSISTANT_ENABLED, Depends(_RESULT_ROWS_BUDGET)],
)
async def get_compare_result(
    handle: str,
    response: Response,
    current_user: User = Depends(get_current_user),
    store: ResultStore = Depends(get_result_store),
    db: Session = Depends(get_db),
) -> CompareResultResponse:
    """The two lists of a file comparison, for the card (doc/AI_TOOL_CHAIN.md §61).

    Only the caller's own ``compare_result`` handle resolves (anything else is the same 404). The
    model never reads these values, so no data-sharing switch applies; the permissions the
    comparison needed (repository files and Nautobot) are checked again, so revoking one stops a
    handle that is still alive.
    """
    try:
        stored = await store.get(current_user.id, handle)
    except ResultStoreUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "result_store_unavailable",
                "message": "Stored results are unavailable",
            },
        ) from exc
    if stored is None or stored.kind != COMPARE_KIND or stored.rows is None:
        raise _result_not_found()
    await _require_recorded_permissions(stored, current_user, db)
    rbac = RBACService(db)
    allowed = await asyncio.to_thread(
        lambda: (
            rbac.has_permission(current_user.id, "git.files", "read")
            and rbac.has_permission(current_user.id, "sources.nautobot", "read")
        )
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "compare_access_denied",
                "message": "You no longer have access to repository files or Nautobot.",
            },
        )
    # The values must not sit in the browser's HTTP cache.
    response.headers["Cache-Control"] = "no-store"
    log_file_compare_view(user_id=current_user.id, handle=handle)
    meta = stored.meta or {}
    filters, counts = meta.get("filters"), meta.get("counts")
    columns, kept = meta.get("columns"), meta.get("kept")
    return CompareResultResponse(
        repository=str(meta.get("repository", "")),
        file=str(meta.get("file", "")),
        key_column=str(meta.get("key_column", "")),
        nautobot_field=str(meta.get("nautobot_field", "")),
        match_mode=str(meta.get("match_mode", "")),
        case_insensitive=bool(meta.get("case_insensitive", False)),
        filters=filters if isinstance(filters, dict) else {},
        counts=counts if isinstance(counts, dict) else {},
        columns=[str(c) for c in columns] if isinstance(columns, list) else [],
        partial=stored.partial,
        kept=kept if isinstance(kept, dict) else None,
        rows=stored.rows,
    )


@router.get(
    "/results/{handle}/ports",
    response_model=PortPanelResponse,
    dependencies=[OPERATOR, USE, ASSISTANT_ENABLED, Depends(_RESULT_ROWS_BUDGET)],
)
async def get_port_panel(
    handle: str,
    response: Response,
    current_user: User = Depends(get_current_user),
    store: ResultStore = Depends(get_result_store),
    service: AiSettingsService = Depends(get_ai_settings_service),
    db: Session = Depends(get_db),
) -> PortPanelResponse:
    """The port panel of a device, for the card (doc/AI_TOOL_CHAIN.md §67).

    Only the caller's own ``port_panel`` handles resolve. It is device output, so the content
    opt-in and the permissions of the run are checked again.
    """
    stored = await _own_content_result(handle, current_user, store, service)
    if stored is None or stored.kind != PANEL_KIND or stored.rows is None:
        raise _result_not_found()
    await _require_recorded_permissions(stored, current_user, db)
    response.headers["Cache-Control"] = "no-store"
    meta = stored.meta or {}
    layout = meta.get("layout")
    return PortPanelResponse(
        device=str(meta.get("device", "")),
        layout=layout if isinstance(layout, dict) else {"blocks": []},
        layout_origin=str(meta.get("layout_origin", "")),
        partial=stored.partial,
        ports=stored.rows,
    )


async def _require_visible_run(run_id: object, user: User) -> None:
    """A diagram of a run is shown only while the run is visible to the user (a workflow can be
    made private after the diagram was drawn)."""
    if not isinstance(run_id, int):
        return
    try:
        await DbRunReader(user.id).get_run(run_id)
    except RunAccessError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "result_access_denied",
                "message": "You no longer have access to the run this diagram was drawn from.",
            },
        ) from exc


@router.get(
    "/results/{handle}/topology",
    response_model=TopologyResponse,
    dependencies=[OPERATOR, USE, ASSISTANT_ENABLED, Depends(_RESULT_ROWS_BUDGET)],
)
async def get_topology(
    handle: str,
    response: Response,
    current_user: User = Depends(get_current_user),
    store: ResultStore = Depends(get_result_store),
    service: AiSettingsService = Depends(get_ai_settings_service),
    db: Session = Depends(get_db),
) -> TopologyResponse:
    """The Mermaid source of a network diagram, for the card (doc/AI_TOOL_CHAIN.md §69).

    Only the caller's own ``topology`` handles resolve. The content opt-in, every other data class
    the diagram was built under and the permissions of its source are checked again.
    """
    stored = await _own_content_result(handle, current_user, store, service)
    if stored is None or stored.kind != TOPOLOGY_KIND or stored.text is None:
        raise _result_not_found()
    await _require_recorded_permissions(stored, current_user, db)
    meta = stored.meta or {}
    await _require_visible_run(meta.get("run_id"), current_user)
    response.headers["Cache-Control"] = "no-store"
    notes = meta.get("notes")
    return TopologyResponse(
        title=str(meta.get("title", "")),
        source=stored.text,
        notes=[str(n) for n in notes] if isinstance(notes, list) else [],
    )

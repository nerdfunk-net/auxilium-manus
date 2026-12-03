"""``POST /ai/chat``: the surface session for the request's context, streamed as server-sent
events."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace

from fastapi import Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from core.auth import get_current_user
from core.database import get_db
from core.models.users import User
from core.rate_limit import rate_limited
from models.ai_assistant import (
    AssistantContext,
    ChatRequest,
    GeneralContext,
    InventoryContext,
    ReportsContext,
    RunViewerContext,
    TemplateEditorContext,
    WorkflowCanvasContext,
)
from routers.ai_assistant.api import router
from routers.ai_assistant.deps import OPERATOR, USE, get_ai_settings_service, raise_http
from services.ai_assistant.agent_loop import DEFAULT_BUDGET
from services.ai_assistant.audit import AuditContext
from services.ai_assistant.batfish_reader import DbBatfishReader
from services.ai_assistant.chat_service import (
    ChatEvent,
    redact_history,
    stream_chat,
)
from services.ai_assistant.exceptions import AiAssistantError
from services.ai_assistant.general_capabilities import (
    build_general_readers,
    resolve_general_grants,
)
from services.ai_assistant.glossary_reader import DbGlossaryReader
from services.ai_assistant.inventory_reader import DbInventoryReader
from services.ai_assistant.known_secrets import try_load_visible_secret_values
from services.ai_assistant.prompts import BASE_SYSTEM_PROMPT
from services.ai_assistant.providers.base import ChatMessage
from services.ai_assistant.redaction import RedactionBudgetExceeded, Redactor
from services.ai_assistant.report_reader import DbReportReader
from services.ai_assistant.results.factory import get_result_store
from services.ai_assistant.run_reader import DbRunReader
from services.ai_assistant.settings_service import AiRuntimeConfig, AiSettingsService
from services.ai_assistant.surfaces import (
    AssistantSession,
    build_general_session,
    build_inventory_session,
    build_reports_session,
    build_run_viewer_session,
    build_template_editor_session,
    build_workflow_editor_session,
)
from services.ai_assistant.template_reader import DbTemplateReader
from services.ai_assistant.tools.base import Toolbox
from services.ai_assistant.workflow_reader import (
    DbReferenceReader,
    DbWorkflowNotesReader,
    DbWorkflowValidator,
)
from services.auth.rbac_service import RBACService

# Chat is the expensive path (an outbound LLM call per request).
_CHAT_BUDGET = rate_limited("ai-chat", attempts=30, window_seconds=60)


def _session_for(
    context: TemplateEditorContext
    | WorkflowCanvasContext
    | RunViewerContext
    | InventoryContext
    | ReportsContext
    | GeneralContext,
    user: User,
    request: Request,
    config: AiRuntimeConfig,
    *,
    can_write_workflows: bool = False,
    can_save_inventories: bool = False,
    general_grants: frozenset[str] = frozenset(),
    workflow_notes: str | None = None,
) -> AssistantSession:
    sharing = config.sharing
    # S5-04: with run / device content shared, scrub the exact secrets the user can resolve.
    known: list[str] | tuple[()] = ()
    if sharing.content:
        loaded = try_load_visible_secret_values(user.id)
        if loaded is None:
            # Fail closed: without the exact credential values only pattern redaction would
            # protect the content, so it is not shared for this request.
            sharing = replace(sharing, content=False)
        else:
            known = loaded
    if isinstance(context, GeneralContext):
        # Which tools and prompt blocks: the capability table (general_capabilities).
        return build_general_session(
            user_id=user.id,
            reader=DbBatfishReader(user.id),
            store=get_result_store(),
            sharing=sharing,
            known_secrets=known,
            readers=build_general_readers(user.id, general_grants, sharing),
        )
    if isinstance(context, ReportsContext):
        return build_reports_session(
            user_id=user.id,
            context=context,
            reader=DbReportReader(user.id, context.source_id, pin_source=True),
            sharing=sharing,
        )
    if isinstance(context, InventoryContext):
        return build_inventory_session(
            user_id=user.id,
            context=context,
            reader=DbInventoryReader(user.id, user.username, context.source_id),
            sharing=sharing,
            may_propose=can_save_inventories,
        )
    if isinstance(context, RunViewerContext):
        return build_run_viewer_session(
            user_id=user.id,
            context=context,
            reader=DbRunReader(user.id),
            sharing=sharing,
            known_secrets=known,
        )
    if isinstance(context, WorkflowCanvasContext):
        registry = getattr(request.app.state, "plugin_service", None)
        if registry is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": "plugin_registry_unavailable",
                    "message": "Plugin registry unavailable",
                },
            )
        return build_workflow_editor_session(
            user_id=user.id,
            context=context,
            registry=registry,
            references=DbReferenceReader(user.id, user.username),
            validator=DbWorkflowValidator(user.id, registry),
            may_propose=can_write_workflows,
            glossary=DbGlossaryReader("workflow_step"),
            notes_reader=DbWorkflowNotesReader(user.id),
            saved_notes=workflow_notes,
            sharing=sharing,
            # ``None`` (values not loadable) withholds the wiki: pattern redaction alone is not
            # enough for free text.
            known_secrets=try_load_visible_secret_values(user.id),
        )
    return build_template_editor_session(
        user_id=user.id,
        context=context,
        reader=DbTemplateReader(user.id),
        known_secrets=known,
    )


@dataclass(frozen=True)
class _SurfaceGrants:
    """What the request's surface may offer, decided while the DB session is open."""

    can_write_workflows: bool = False
    can_save_inventories: bool = False
    general: frozenset[str] = frozenset()
    # The workflow's wiki for the prompt: "" = no notes yet, None = not readable or no workflow.
    workflow_notes: str | None = None


def _surface_grants(context: AssistantContext | None, user_id: int, db: Session) -> _SurfaceGrants:
    """The permission checks each surface needs before its session is built (one place per
    surface; the tools check their own permission again on every call)."""
    rbac = RBACService(db)
    if isinstance(context, InventoryContext):
        # An inventory proposal is only useful to someone who can save it.
        return _SurfaceGrants(
            can_save_inventories=rbac.has_permission(user_id, "sources.nautobot", "write")
        )
    if isinstance(context, GeneralContext):
        # Permissions, operator switches and source checks of every general capability; each
        # reader checks its permission again on every call.
        return _SurfaceGrants(general=resolve_general_grants(db, user_id, rbac.has_permission))
    if isinstance(context, WorkflowCanvasContext):
        # S5-08: the editor tools list real credentials / sources / inventories, so they
        # need the same permission the workflow list does; proposing needs write.
        if not rbac.has_permission(user_id, "workflows", "read"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "workflows_read_required",
                    "message": "The workflow assistant requires workflows:read",
                },
            )
        can_write = rbac.has_permission(user_id, "workflows", "write")
        notes = None
        if context.workflow_id is not None:
            # The wiki is always read for the prompt; the reader applies visibility rules.
            notes = DbWorkflowNotesReader(user_id).read_notes_sync(context.workflow_id)
        return _SurfaceGrants(can_write_workflows=can_write, workflow_notes=notes)
    return _SurfaceGrants()


def _sse(event: ChatEvent) -> str:
    return f"event: {event.event}\ndata: {json.dumps(event.data)}\n\n"


@router.post("/chat", dependencies=[OPERATOR, USE, Depends(_CHAT_BUDGET)])
def chat(
    body: ChatRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    service: AiSettingsService = Depends(get_ai_settings_service),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    try:
        config: AiRuntimeConfig = service.require_runtime_config(current_user.id)
        grants = _surface_grants(body.context, current_user.id, db)
    except AiAssistantError as exc:
        raise_http(exc)
    finally:
        # A StreamingResponse keeps get_db's session open until the stream ends (up to
        # minutes); release the pooled connection now. The stream never touches the DB.
        db.close()
    messages = [ChatMessage(role=m.role, content=m.content) for m in body.messages]
    system = BASE_SYSTEM_PROMPT
    toolbox: Toolbox | None = None
    budget = DEFAULT_BUDGET
    if body.context is not None:
        try:
            session = _session_for(
                body.context,
                current_user,
                request,
                config,
                can_write_workflows=grants.can_write_workflows,
                can_save_inventories=grants.can_save_inventories,
                general_grants=grants.general,
                workflow_notes=grants.workflow_notes,
            )
        except RedactionBudgetExceeded as exc:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail={"code": "ai_context_too_large", "message": str(exc)},
            ) from exc
        system, toolbox, budget = session.system, session.toolbox, session.budget
        # The user's own token cap replaces the surface default, only where a surface has one
        # (the editors have none and keep it).
        if config.max_turn_tokens is not None and budget.max_total_tokens is not None:
            budget = replace(budget, max_total_tokens=config.max_turn_tokens)
    try:
        # The re-sent history is redacted like a saved conversation, with the session's own
        # redactor (one token table) or a fresh one for plain chat (AT3-02, D3).
        messages = redact_history(messages, toolbox.redactor if toolbox is not None else Redactor())
    except RedactionBudgetExceeded as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail={"code": "ai_context_too_large", "message": str(exc)},
        ) from exc

    audit = AuditContext(
        user_id=current_user.id,
        surface=body.context.surface if body.context is not None else "plain",
        provider=config.provider,
        model=config.model,
    )

    async def event_stream() -> AsyncIterator[str]:
        async for event in stream_chat(
            config, messages, system=system, toolbox=toolbox, audit=audit, budget=budget
        ):
            yield _sse(event)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

"""How a tool reads a stored result by handle (AT9a-09).

The store key, the handle field, and the one function that turns a handle into a stored result or a
ready-made answer saying why it cannot be used. Every handle-reading tool (``query_result``,
``fetch_slice``, ``diff_results``, the parse, learn, neighbour and interface tools) imports from
here, so none of them imports ``result_tools`` for plumbing.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Collection

from pydantic import Field

from core.database import SessionLocal
from services.ai_assistant.data_sharing import not_shared_marker
from services.ai_assistant.results.store import (
    ResultStore,
    ResultStoreUnavailableError,
    StoredResult,
)
from services.ai_assistant.tools.base import ToolContext, ToolOutput
from services.auth.rbac_service import RBACService

# Key of the ``ResultStore`` in ``ToolContext.extras``; the surface builder puts it there.
RESULT_STORE_KEY = "result_store"
# Optional key of an ``async (permissions) -> bool`` in ``ToolContext.extras`` that answers whether
# the user still holds every permission; without it the database is asked (D2-a).
PERMISSION_CHECK_KEY = "permission_check"

HANDLE_FIELD = Field(
    min_length=1,
    max_length=64,
    description="Handle of a stored result, for example 'res_8f3a1c0d2b4e'",
)
_EXPIRED = (
    "Unknown or expired handle. Stored results expire after a few hours and belong to one user; "
    "run the tool that produced it again."
)


_ACCESS_LOST = (
    "You no longer have the access this result was read with, so it cannot be used. Run the tool "
    "that produced it again."
)


def _holds_all(user_id: int, required: Collection[str]) -> bool:
    with SessionLocal() as db:
        rbac = RBACService(db)
        return all(rbac.has_permission(user_id, *p.split(":", 1)) for p in required)


async def holds_permissions(user_id: int, required: Collection[str]) -> bool:
    """Whether the user holds every ``resource:action`` in ``required`` now (database read)."""
    return await asyncio.to_thread(_holds_all, user_id, required)


def result_store(ctx: ToolContext) -> ResultStore:
    return ctx.extras[RESULT_STORE_KEY]


async def load_stored_result(ctx: ToolContext, handle: str) -> StoredResult | ToolOutput:
    """The stored result, or a ready-made ToolOutput saying why it cannot be used."""
    try:
        stored = await result_store(ctx).get(ctx.user_id, handle)
    except ResultStoreUnavailableError:
        return ToolOutput(
            "The result store is unavailable right now; stored results cannot be read. "
            "Run the original tool again.",
            is_error=True,
        )
    # A result kept for the user's card only (the file comparison, doc/AI_TOOL_CHAIN.md §61): the
    # model must never read it, whatever the user's switches say. Same answer as an unknown handle.
    if stored is None or (stored.meta or {}).get("model_hidden") is True:
        return ToolOutput(_EXPIRED, is_error=True)
    ctx.audit_refs.add(f"result:{handle}")
    # Every class the result was read under, not just one (AT4-01).
    withheld = stored.withheld_class(ctx.sharing)
    if withheld is not None:
        return ToolOutput(json.dumps(not_shared_marker(withheld)))
    if stored.permissions:
        check: Callable[[frozenset[str]], Awaitable[bool]] = ctx.extras.get(
            PERMISSION_CHECK_KEY
        ) or (lambda required: holds_permissions(ctx.user_id, required))
        if not await check(stored.permissions):
            return ToolOutput(_ACCESS_LOST, is_error=True)
    return stored

"""What the Batfish tools and the neighbour tools share: the reader key, the reader call with its
errors, the source choice, and the snapshot context of an answer.

The neighbour tools (``neighbor_tools.py``) read the model the same way as the Batfish tools, so the
shared part lives here and neither module imports the other.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from services.ai_assistant.batfish_contract import (
    BatfishAccessError,
    BatfishAnswer,
    BatfishInputError,
    BatfishReader,
    BatfishUnavailableError,
    QueryKind,
)
from services.ai_assistant.data_sharing import DataClass
from services.ai_assistant.tools.base import ToolContext, ToolOutput
from services.ai_assistant.tools.batfish_inputs import Target
from services.ai_assistant.tools.output import gate

# Key of the ``BatfishReader`` in ``ToolContext.extras``; the surface builder puts it there.
BATFISH_READER_KEY = "batfish"


def reader_of(ctx: ToolContext) -> BatfishReader:
    return ctx.extras[BATFISH_READER_KEY]


def error_output(exc: Exception) -> ToolOutput:
    if isinstance(exc, BatfishInputError):
        return ToolOutput(str(exc), is_error=True)
    if isinstance(exc, BatfishAccessError):
        return ToolOutput("Batfish queries are not available to this user.", is_error=True)
    return ToolOutput(
        "Batfish is not reachable right now. Tell the user and try again later.", is_error=True
    )


READER_ERRORS = (BatfishAccessError, BatfishInputError, BatfishUnavailableError)


def single_source(sources: list[str]) -> str | dict[str, Any]:
    """The one configured Batfish source, or why there is none to take: ``no_source``, or
    ``source_required`` with the sorted ids. Shared with the device-name tool, which reports the
    status; the Batfish tools turn it into an error sentence."""
    if not sources:
        return {"status": "no_source"}
    if len(sources) > 1:
        return {"status": "source_required", "sources": sorted(sources)}
    return sources[0]


async def choose_source(ctx: ToolContext, requested: str | None) -> str | ToolOutput:
    if requested:
        return requested
    try:
        chosen = single_source(await reader_of(ctx).list_sources())
    except READER_ERRORS as exc:
        return error_output(exc)
    if isinstance(chosen, str):
        return chosen
    if chosen["status"] == "no_source":
        return ToolOutput("No Batfish source is configured.", is_error=True)
    return ToolOutput(
        f"Several Batfish sources are configured ({', '.join(chosen['sources'])}); "
        "pass source_id to choose one.",
        is_error=True,
    )


async def call_reader[T](
    ctx: ToolContext,
    args: Target,
    data_class: DataClass,
    read: Callable[[BatfishReader, str], Awaitable[T]],
) -> tuple[str, T] | ToolOutput:
    """The preamble every snapshot read shares: the data-class gate, the source, the audit ref,
    then ``read(reader, source)`` with the reader's errors turned into tool answers."""
    if (blocked := gate(ctx, data_class)) is not None:
        return blocked
    source = await choose_source(ctx, args.source_id)
    if isinstance(source, ToolOutput):
        return source
    ctx.audit_refs.add(f"batfish:{source}/{args.network}")
    try:
        result = await read(reader_of(ctx), source)
    except READER_ERRORS as exc:
        return error_output(exc)
    return source, result


async def run_target_query(
    ctx: ToolContext,
    args: Target,
    kind: QueryKind,
    params: dict[str, Any],
) -> tuple[str, BatfishAnswer] | ToolOutput:
    return await call_reader(
        ctx,
        args,
        DataClass.ADDRESSES,
        lambda reader, source: reader.query(kind, source, args.network, args.snapshot, params),
    )


def snapshot_context(
    source: str, network: str, snapshot: str, created: str | None
) -> dict[str, Any]:
    """Which snapshot an answer rests on; the model must say which one it used and how old."""
    return {
        "source_id": source,
        "network": network,
        "snapshot": snapshot,
        "snapshot_created": created,
    }


def answer_context(source: str, args: Target, answer: BatfishAnswer) -> dict[str, Any]:
    """What the answer rests on. The model must say which snapshot it used and how old it is."""
    context = snapshot_context(source, args.network, answer.snapshot, answer.snapshot_created)
    if answer.nodes_resolved:
        # The rows use the Batfish names; this says which device the user's name meant.
        context["nodes_resolved"] = dict(answer.nodes_resolved)
    return context

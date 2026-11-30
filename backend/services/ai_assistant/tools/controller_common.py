"""What the Catalyst Center and ACI tools share (H5, AT8-03, AT8-04; D8-b).

Both families read the same way: ask their reader for the sources a call reads (the reader checks
the permission and charges the budget), read every source at once, turn a failing source into a
fixed sentence of its own entry, and answer "could not be read" only when no source answered.
Each family keeps its lookups, its field rules, its handlers and its own wording: a
``Controller`` carries the fixed sentences (tests pin them by text).

Not used by the Nautobot or Batfish tools: their source model differs (AT11).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from services.ai_assistant.controller_reader import BudgetExceededError
from services.ai_assistant.tools.base import ToolContext, ToolOutput

#: One failed source in an answer: ``{"source_id": ..., "error": <fixed sentence>}``.
SourceError = dict[str, str]


class _Source(Protocol):
    @property
    def source_id(self) -> str: ...


class _Reader(Protocol):
    async def sources(self, *, only: str | None = None, cost: int = 1) -> tuple[Any, ...]: ...


@dataclass(frozen=True)
class Controller:
    """One controller family's reader key, reader errors and fixed sentences."""

    #: Key of the reader in ``ToolContext.extras``.
    reader_key: str
    #: Prefix of the audit ref of each source a call reads (``aci:<source_id>``, D9).
    audit_kind: str
    #: Subject of the "could not be read" answer ("Catalyst Center", "The ACI fabric").
    subject: str
    #: The reader's errors, mapped to the answers below.
    access_error: type[Exception]
    not_configured_error: type[Exception]
    unusable_error: type[Exception]
    not_configured: ToolOutput
    unusable: ToolOutput
    no_access: ToolOutput
    rate_limited: ToolOutput
    #: "No usable … source '{only}'." for a source the user named that is not there.
    unknown_source: str
    #: A short fixed sentence for a failed controller call; never text from the response.
    failure_sentence: Callable[[BaseException], str]
    #: The exceptions that mean "this source failed" (anything else is a programming error).
    source_errors: tuple[type[BaseException], ...] = field(default=())


async def sources_or_error(
    ctx: ToolContext, controller: Controller, *, only: str | None = None, cost: int = 1
) -> tuple[Any, ...] | ToolOutput:
    """The sources a call reads, or the family's fixed answer why there are none.

    The reader checks the permission and charges ``cost`` per source before any request.
    Each source the call reads is recorded in the turn's audit line by its id, never a device
    name (D9).
    """
    reader: _Reader = ctx.extras[controller.reader_key]
    try:
        sources = await reader.sources(only=only, cost=cost)
    except controller.not_configured_error:
        return controller.not_configured
    except controller.unusable_error:
        return controller.unusable
    except controller.access_error:
        return controller.no_access
    except BudgetExceededError:
        return controller.rate_limited
    if not sources:
        return ToolOutput(controller.unknown_source.format(only=only), is_error=True)
    ctx.audit_refs.update(f"{controller.audit_kind}:{s.source_id}" for s in sources)
    return sources


def source_error(controller: Controller, source: _Source, exc: BaseException) -> SourceError:
    return {"source_id": source.source_id, "error": controller.failure_sentence(exc)}


async def read_each[S: _Source, R](
    controller: Controller,
    sources: Sequence[S],
    read: Callable[[S], Awaitable[R]],
    *,
    known: Mapping[type[BaseException], str] | None = None,
) -> tuple[list[R], list[SourceError]]:
    """``read`` every source at once; results and failed sources, both in source order.

    A source that raises one of ``known`` gets that sentence, one of the family's source errors
    its failure sentence; any other exception is a programming error and propagates.
    """
    sentences = dict(known or {})

    async def one(source: S) -> R | _Failed:
        try:
            return await read(source)
        except tuple(sentences) as exc:
            sentence = next(text for kind, text in sentences.items() if isinstance(exc, kind))
            return _Failed({"source_id": source.source_id, "error": sentence})
        except controller.source_errors as exc:
            return _Failed(source_error(controller, source, exc))

    results: list[R] = []
    errors: list[SourceError] = []
    for outcome in await asyncio.gather(*(one(s) for s in sources)):
        if isinstance(outcome, _Failed):
            errors.append(outcome.entry)
        else:
            results.append(outcome)
    return results, errors


@dataclass(frozen=True)
class _Failed:
    entry: SourceError


def none_read(
    controller: Controller,
    errors: Sequence[SourceError],
    *,
    verb: str = "read",
    subject: str | None = None,
) -> ToolOutput:
    """The answer when no source answered: every source's fixed sentence."""
    detail = "; ".join(f"source '{e['source_id']}': {e['error']}" for e in errors)
    return ToolOutput(
        f"{subject or controller.subject} could not be {verb}. {detail}", is_error=True
    )


def all_failed(
    controller: Controller,
    *,
    found: bool,
    errors: Sequence[SourceError],
    sources: int,
    verb: str = "read",
) -> ToolOutput | None:
    """``none_read`` when every source failed and nothing was found, else ``None``: a lookup
    that found nothing on a working source is an answer, not an error."""
    if found or not errors or len(errors) < sources:
        return None
    return none_read(controller, errors, verb=verb)

"""The tool loop: call the model, run any tools it asks for, feed results back, repeat.

Runs entirely server-side inside one request. The client never sees tool_use / tool_result
blocks, only neutral ``tool`` status events and ``proposal`` events. Bounded by the surface's
``RunBudget`` (tool steps, tokens, seconds; steps clamped to ``HARD_MAX_TOOL_STEPS``) so a
confused model cannot loop forever or burn a user's quota.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import aclosing
from dataclasses import dataclass, field

from services.ai_assistant.audit import safe_label
from services.ai_assistant.events import ChatEvent
from services.ai_assistant.providers.base import (
    ChatMessage,
    LlmProvider,
    ProviderRequestError,
    ProviderUnavailableError,
    StreamEvent,
    ToolResult,
    ToolSpec,
)
from services.ai_assistant.tool_labels import tool_label
from services.ai_assistant.tools.base import Toolbox

logger = logging.getLogger(__name__)
# One line per model call; a child logger, so ``logger`` keeps only the per-turn summary.
call_logger = logger.getChild("calls")

MAX_TOOL_STEPS = 8
# No surface may ask for more than this, whatever its budget says (doc/AI_TOOL_CHAIN.md §6.4).
HARD_MAX_TOOL_STEPS = 24
MAX_OUTPUT_TOKENS = 16000
# Cumulative input + output tokens one question may use on a surface with a token budget, unless
# the user set their own (``user_ai_settings.max_turn_tokens``).
DEFAULT_TURN_TOKENS = 400_000
# Wall-clock limit of one turn on every surface (D6-c): a local model is much slower than a hosted
# one and every step re-sends the conversation, so one figure for all.
MAX_TURN_SECONDS = 300


@dataclass(frozen=True)
class RunBudget:
    """Limits for one chat turn. A surface picks its own; the step count is clamped to
    ``HARD_MAX_TOOL_STEPS``. ``max_total_tokens`` counts input plus output tokens of every
    provider call in the turn (input is re-sent each step, so it grows fast); ``max_seconds``
    is wall-clock time since the turn began. ``None`` means no limit of that kind."""

    max_tool_steps: int = MAX_TOOL_STEPS
    max_total_tokens: int | None = None
    max_seconds: float | None = None

    def __post_init__(self) -> None:
        if self.max_tool_steps < 1:
            raise ValueError("max_tool_steps must be at least 1")
        object.__setattr__(self, "max_tool_steps", min(self.max_tool_steps, HARD_MAX_TOOL_STEPS))


DEFAULT_BUDGET = RunBudget(max_seconds=MAX_TURN_SECONDS)

_TOO_LONG = "The assistant took too long for one question; please narrow the request"


@dataclass
class _Timings:
    """Where the seconds of one turn went, for the log (never sent to the client).

    One entry per model call (``model``) and per tool call (``tool:<name>``). Only names and
    durations are kept: no tool input and no tool output, which may hold device data.
    """

    steps: list[tuple[str, float]] = field(default_factory=list)

    def add(self, label: str, seconds: float) -> None:
        self.steps.append((label, seconds))

    def tool_label(self, name: str) -> str:
        return "tool:" + safe_label(name)

    def describe(self, elapsed: float, tokens: int) -> str:
        model = sum(s for label, s in self.steps if label == "model")
        tools = sum(s for label, s in self.steps if label != "model")
        listing = " ".join(f"{label}={seconds:.1f}s" for label, seconds in self.steps)
        return (
            f"elapsed={elapsed:.1f}s model={model:.1f}s tools={tools:.1f}s tokens={tokens} "
            f"steps=[{listing}]"
        )


async def _within_budget(
    stream: AsyncIterator[StreamEvent],
    time_left: Callable[[], float | None],
    stop: Callable[[str, str], ProviderRequestError],
) -> AsyncGenerator[StreamEvent]:
    """The events of a model call, each awaited under what is left of the time budget (AT2-03).

    The deadline is applied per event and never around a ``yield``: a timeout scope that stays open
    while the consumer runs would cancel the consumer's own work. A stream that outlives the budget
    is closed (the provider's ``async with`` releases the connection) and ends the turn.
    """
    events = stream.__aiter__()
    try:
        while True:
            try:
                event = await asyncio.wait_for(events.__anext__(), timeout=time_left())
            except StopAsyncIteration:
                return
            except TimeoutError as exc:
                raise stop("time budget used up inside a model call", _TOO_LONG) from exc
            yield event
    finally:
        close = getattr(events, "aclose", None)
        if close is not None:
            await close()


@dataclass
class _Run:
    """The state of one turn: what the loop has spent, and the conversation it is building."""

    budget: RunBudget
    clock: Callable[[], float]
    conversation: list[ChatMessage]
    started: float
    timings: _Timings = field(default_factory=_Timings)
    input_tokens: int = 0
    output_tokens: int = 0
    wrote_text: bool = False
    # Set by ``_model_call``: the provider's closing event and the text it streamed.
    turn: StreamEvent | None = None
    step_text: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return self.timings.describe(
            self.clock() - self.started, self.input_tokens + self.output_tokens
        )

    def stop(self, reason: str, message: str) -> ProviderRequestError:
        """The error for a spent budget, after logging which step ate it."""
        logger.warning("Ask the Net turn stopped, %s: %s", reason, self.summary())
        return ProviderRequestError(message)

    def time_left(self) -> float | None:
        """Seconds left in the budget, ``None`` without a time limit; raises once it is used up
        (at exactly ``max_seconds`` too). Read before every model call and every tool, and the
        tool itself is cancelled when it outlives what is left."""
        if self.budget.max_seconds is None:
            return None
        left = self.budget.max_seconds - (self.clock() - self.started)
        if left <= 0:
            raise self.stop(
                f"time budget used up (limit={self.budget.max_seconds:.0f}s)", _TOO_LONG
            )
        return left


async def _model_call(
    run: _Run, provider: LlmProvider, *, model: str, system: str, specs: list[ToolSpec]
) -> AsyncGenerator[ChatEvent]:
    """One model call: yields its ``text`` events; leaves the closing event in ``run.turn``."""
    run.turn = None
    run.step_text = []
    separate = run.wrote_text
    model_started = run.clock()
    stream = provider.stream(
        model=model,
        system=system,
        messages=run.conversation,
        max_tokens=MAX_OUTPUT_TOKENS,
        tools=specs,
    )
    # aclosing: when the consumer stops early the model stream is closed now, not by the
    # garbage collector (the provider connection would stay open and keep generating).
    async with aclosing(_within_budget(stream, run.time_left, run.stop)) as events:
        async for event in events:
            if event.type == "text":
                if separate and event.text:
                    yield ChatEvent("text", {"text": "\n\n"})
                    separate = False
                run.step_text.append(event.text)
                run.wrote_text = run.wrote_text or bool(event.text)
                yield ChatEvent("text", {"text": event.text})
            else:
                run.turn = event
    run.timings.add("model", run.clock() - model_started)


def _count_turn(run: _Run, turn: StreamEvent, step: int) -> None:
    run.input_tokens += turn.input_tokens
    run.output_tokens += turn.output_tokens
    # One line per model call: ``input`` is what THIS request sent (the whole conversation),
    # ``total`` the running sum the budget counts. Counts only, no content.
    call_logger.info(
        "Ask the Net model call: step=%d input=%d output=%d total=%d limit=%s "
        "messages=%d tools_called=%d",
        step,
        turn.input_tokens,
        turn.output_tokens,
        run.input_tokens + run.output_tokens,
        run.budget.max_total_tokens,
        len(run.conversation),
        len(turn.tool_calls),
    )


def _enforce_limits(run: _Run, step: int) -> None:
    """Raise when the tool steps or the tokens of the turn are used up."""
    if step == run.budget.max_tool_steps:
        raise run.stop(
            f"tool step limit reached ({run.budget.max_tool_steps})",
            "The assistant used too many tool steps; please narrow the request",
        )
    spent = run.input_tokens + run.output_tokens
    limit = run.budget.max_total_tokens
    if limit is not None and spent > limit:
        raise run.stop(
            f"token budget used up (limit={limit})",
            f"The assistant used too many tokens for one question "
            f"({spent:,} of {limit:,} allowed; the "
            f"limit can be changed in the AI assistant settings), please narrow the request",
        )


async def _run_tools(run: _Run, toolbox: Toolbox, turn: StreamEvent) -> AsyncGenerator[ChatEvent]:
    """Run the tools a turn asked for and append the assistant message and the results."""
    run.conversation.append(
        ChatMessage(
            role="assistant",
            content="".join(run.step_text),
            tool_calls=turn.tool_calls,
            raw=turn.raw,
        )
    )
    results: list[ToolResult] = []
    for call in turn.tool_calls:
        remaining = run.time_left()
        label = tool_label(call.name)
        yield ChatEvent(
            "tool", {"id": call.id, "name": call.name, "status": "running", "label": label}
        )
        tool_started = run.clock()
        try:
            output = await asyncio.wait_for(toolbox.execute(call), timeout=remaining)
        except TimeoutError as exc:
            run.timings.add(run.timings.tool_label(call.name), run.clock() - tool_started)
            raise run.stop("time budget used up inside a tool", _TOO_LONG) from exc
        run.timings.add(run.timings.tool_label(call.name), run.clock() - tool_started)
        yield ChatEvent(
            "tool",
            {
                "id": call.id,
                "name": call.name,
                "label": label,
                "status": "error" if output.is_error else "done",
                "truncated": output.truncated,
                "withheld": list(output.withheld),
            },
        )
        if output.proposal is not None:
            yield ChatEvent("proposal", output.proposal)
        results.append(ToolResult(call.id, output.content, output.is_error))
    run.conversation.append(ChatMessage(role="user", tool_results=tuple(results)))


async def run_agent(
    *,
    provider: LlmProvider,
    model: str,
    system: str,
    messages: list[ChatMessage],
    toolbox: Toolbox | None,
    budget: RunBudget = DEFAULT_BUDGET,
    clock: Callable[[], float] = time.monotonic,
) -> AsyncIterator[ChatEvent]:
    """Yields ``text`` / ``tool`` / ``proposal`` events and a cumulative ``usage`` after every
    provider turn. Provider errors propagate."""
    run = _Run(budget=budget, clock=clock, conversation=list(messages), started=clock())
    specs = toolbox.specs() if toolbox is not None else []
    for step in range(budget.max_tool_steps + 1):
        run.time_left()
        async with aclosing(
            _model_call(run, provider, model=model, system=system, specs=specs)
        ) as events:
            async for event in events:
                yield event
        turn = run.turn
        if turn is None:
            raise ProviderUnavailableError("The provider returned no response")
        _count_turn(run, turn, step)
        # After every provider turn (cumulative), not once at the end: a turn that then fails
        # (cut off, too many steps) has still spent the tokens, and the audit must see them.
        yield ChatEvent(
            "usage", {"input_tokens": run.input_tokens, "output_tokens": run.output_tokens}
        )
        if turn.stop_reason == "max_tokens":
            raise ProviderRequestError("The response was cut off; try a shorter request")
        if not turn.tool_calls or toolbox is None:
            break
        _enforce_limits(run, step)
        async with aclosing(_run_tools(run, toolbox, turn)) as events:
            async for event in events:
                yield event
    logger.info("Ask the Net turn finished: %s", run.summary())

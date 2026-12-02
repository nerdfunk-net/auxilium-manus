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
    conversation = list(messages)
    specs = toolbox.specs() if toolbox is not None else []
    input_tokens = 0
    output_tokens = 0
    wrote_text = False
    started = clock()
    max_steps = budget.max_tool_steps
    timings = _Timings()

    def summary() -> str:
        return timings.describe(clock() - started, input_tokens + output_tokens)

    def stop(reason: str, message: str) -> ProviderRequestError:
        """The error for a spent budget, after logging which step ate it."""
        logger.warning("Ask the Net turn stopped, %s: %s", reason, summary())
        return ProviderRequestError(message)

    def time_left() -> float | None:
        """Seconds left in the budget, ``None`` without a time limit; raises once it is used up
        (at exactly ``max_seconds`` too). Read before every model call and every tool, and the
        tool itself is cancelled when it outlives what is left."""
        if budget.max_seconds is None:
            return None
        left = budget.max_seconds - (clock() - started)
        if left <= 0:
            raise stop(f"time budget used up (limit={budget.max_seconds:.0f}s)", _TOO_LONG)
        return left

    for step in range(max_steps + 1):
        time_left()
        turn: StreamEvent | None = None
        step_text: list[str] = []
        separate = wrote_text
        model_started = clock()
        stream = provider.stream(
            model=model,
            system=system,
            messages=conversation,
            max_tokens=MAX_OUTPUT_TOKENS,
            tools=specs,
        )
        # aclosing: when the consumer stops early the model stream is closed now, not by the
        # garbage collector (the provider connection would stay open and keep generating).
        async with aclosing(_within_budget(stream, time_left, stop)) as events:
            async for event in events:
                if event.type == "text":
                    if separate and event.text:
                        yield ChatEvent("text", {"text": "\n\n"})
                        separate = False
                    step_text.append(event.text)
                    wrote_text = wrote_text or bool(event.text)
                    yield ChatEvent("text", {"text": event.text})
                else:
                    turn = event

        timings.add("model", clock() - model_started)
        if turn is None:
            raise ProviderUnavailableError("The provider returned no response")
        input_tokens += turn.input_tokens
        output_tokens += turn.output_tokens
        # One line per model call: ``input`` is what THIS request sent (the whole conversation),
        # ``total`` the running sum the budget counts. Counts only, no content.
        call_logger.info(
            "Ask the Net model call: step=%d input=%d output=%d total=%d limit=%s "
            "messages=%d tools_called=%d",
            step,
            turn.input_tokens,
            turn.output_tokens,
            input_tokens + output_tokens,
            budget.max_total_tokens,
            len(conversation),
            len(turn.tool_calls),
        )
        # After every provider turn (cumulative), not once at the end: a turn that then fails
        # (cut off, too many steps) has still spent the tokens, and the audit must see them.
        yield ChatEvent("usage", {"input_tokens": input_tokens, "output_tokens": output_tokens})

        if turn.stop_reason == "max_tokens":
            raise ProviderRequestError("The response was cut off; try a shorter request")
        if not turn.tool_calls or toolbox is None:
            break
        if step == max_steps:
            raise stop(
                f"tool step limit reached ({max_steps})",
                "The assistant used too many tool steps; please narrow the request",
            )
        if budget.max_total_tokens is not None and (
            input_tokens + output_tokens > budget.max_total_tokens
        ):
            raise stop(
                f"token budget used up (limit={budget.max_total_tokens})",
                f"The assistant used too many tokens for one question "
                f"({input_tokens + output_tokens:,} of {budget.max_total_tokens:,} allowed; the "
                f"limit can be changed in the AI assistant settings), please narrow the request",
            )

        conversation.append(
            ChatMessage(
                role="assistant",
                content="".join(step_text),
                tool_calls=turn.tool_calls,
                raw=turn.raw,
            )
        )
        results: list[ToolResult] = []
        for call in turn.tool_calls:
            remaining = time_left()
            label = tool_label(call.name)
            yield ChatEvent(
                "tool", {"id": call.id, "name": call.name, "status": "running", "label": label}
            )
            tool_started = clock()
            try:
                output = await asyncio.wait_for(toolbox.execute(call), timeout=remaining)
            except TimeoutError as exc:
                timings.add(timings.tool_label(call.name), clock() - tool_started)
                raise stop("time budget used up inside a tool", _TOO_LONG) from exc
            timings.add(timings.tool_label(call.name), clock() - tool_started)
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
        conversation.append(ChatMessage(role="user", tool_results=tuple(results)))
    logger.info("Ask the Net turn finished: %s", summary())

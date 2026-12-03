"""Agent loop + toolbox against a scripted provider (no network)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict

from services.ai_assistant.agent_loop import MAX_TOOL_STEPS, run_agent
from services.ai_assistant.chat_service import stream_chat
from services.ai_assistant.events import ChatEvent
from services.ai_assistant.providers.base import (
    ChatMessage,
    ProviderRequestError,
    ProviderUnavailableError,
    StreamEvent,
    ToolCall,
)
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.settings_service import AiRuntimeConfig
from services.ai_assistant.tools.base import (
    MAX_TOOL_OUTPUT_CHARS,
    Tool,
    Toolbox,
    ToolContext,
    ToolOutput,
)

CONFIG = AiRuntimeConfig(
    provider="anthropic",
    model="claude-haiku-5-5",
    base_url=None,
    api_key="sk-ant-test",
    share_inventory_data=False,
    share_content_data=False,
)


class Echo(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str


class ScriptedProvider:
    """Each ``stream`` call plays the next scripted response (a list of StreamEvents)."""

    def __init__(self, responses: list[list[StreamEvent]]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def stream(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        for event in self.responses.pop(0):
            yield event


def _text(text: str) -> StreamEvent:
    return StreamEvent(type="text", text=text)


def _turn(*calls: ToolCall, stop: str = "end_turn", raw: Any = "RAW", i: int = 1, o: int = 1):
    return StreamEvent(
        type="turn",
        tool_calls=tuple(calls),
        stop_reason=stop,
        raw=raw,
        input_tokens=i,
        output_tokens=o,
    )


def _call(id_: str = "t1", name: str = "echo", **input_: Any) -> ToolCall:
    return ToolCall(id=id_, name=name, input=input_ or {"value": "hi"})


def _toolbox(handler=None) -> Toolbox:
    async def default(ctx: ToolContext, args: Echo) -> ToolOutput:
        return ToolOutput(f"echo:{args.value}")

    tool = Tool("echo", "Echo a value", Echo, handler or default)
    return Toolbox([tool], ToolContext(user_id=1, redactor=Redactor()))


def _run(provider: ScriptedProvider, toolbox: Toolbox | None) -> list[ChatEvent]:
    async def go() -> list[ChatEvent]:
        return [
            e
            async for e in run_agent(
                provider=provider,
                model="m",
                system="s",
                messages=[ChatMessage(role="user", content="hi")],
                toolbox=toolbox,
            )
        ]

    return asyncio.run(go())


def test_tool_round_trip_feeds_results_back_and_echoes_raw_blocks() -> None:
    provider = ScriptedProvider(
        [
            [_text("Checking."), _turn(_call(), stop="tool_use", raw="RAW1", i=10, o=3)],
            [_text("Done."), _turn(i=20, o=4)],
        ]
    )

    events = _run(provider, _toolbox())

    names = [(e.event, e.data.get("status") or e.data.get("text")) for e in events]
    assert names == [
        ("text", "Checking."),
        ("usage", None),
        ("tool", "running"),
        ("tool", "done"),
        ("text", "\n\n"),
        ("text", "Done."),
        ("usage", None),
    ]
    # Usage is reported after every provider turn, cumulatively.
    usages = [e.data for e in events if e.event == "usage"]
    assert usages == [
        {"input_tokens": 10, "output_tokens": 3},
        {"input_tokens": 30, "output_tokens": 7},
    ]
    second = provider.calls[1]["messages"]
    assert second[-2].role == "assistant" and second[-2].raw == "RAW1"
    assert second[-2].tool_calls[0].name == "echo"
    assert second[-1].tool_results[0].content == "echo:hi"
    assert provider.calls[0]["tools"][0].name == "echo"


def test_proposal_goes_to_the_client_but_not_into_the_model_result() -> None:
    async def propose(ctx: ToolContext, args: Echo) -> ToolOutput:
        return ToolOutput("proposal accepted", proposal={"kind": "template", "content": "NEW"})

    provider = ScriptedProvider([[_turn(_call(), stop="tool_use")], [_text("ok"), _turn()]])

    events = _run(provider, _toolbox(propose))

    proposal = [e for e in events if e.event == "proposal"]
    assert proposal[0].data == {"kind": "template", "content": "NEW"}
    assert provider.calls[1]["messages"][-1].tool_results[0].content == "proposal accepted"


def test_step_limit_stops_a_runaway_loop() -> None:
    looping = [[_turn(_call(f"t{i}"), stop="tool_use")] for i in range(MAX_TOOL_STEPS + 3)]
    provider = ScriptedProvider(looping)

    async def go() -> list[ChatEvent]:
        return [
            e
            async for e in stream_chat(
                CONFIG,
                [ChatMessage(role="user", content="hi")],
                provider_factory=lambda *a, **k: provider,
                toolbox=_toolbox(),
            )
        ]

    events = asyncio.run(go())

    assert [e.event for e in events][-2:] == ["error", "done"]
    assert len(provider.calls) == MAX_TOOL_STEPS + 1


def test_cut_off_response_with_tool_call_does_not_run_the_tool() -> None:
    ran: list[str] = []

    async def handler(ctx: ToolContext, args: Echo) -> ToolOutput:
        ran.append(args.value)
        return ToolOutput("x")

    provider = ScriptedProvider([[_turn(_call(), stop="max_tokens")]])

    async def go() -> list[ChatEvent]:
        return [
            e
            async for e in stream_chat(
                CONFIG,
                [ChatMessage(role="user", content="hi")],
                provider_factory=lambda *a, **k: provider,
                toolbox=_toolbox(handler),
            )
        ]

    events = asyncio.run(go())

    assert ran == []
    assert [e.event for e in events] == ["usage", "error", "done"]


def test_cut_off_stream_ends_with_error_and_done() -> None:
    class CutOffProvider:
        """A stream the provider adapter reports as cut off (no terminal marker)."""

        async def stream(self, **_kwargs):
            yield _text("partial answer")
            raise ProviderUnavailableError("The answer was cut off before it was complete")

    async def go() -> list[ChatEvent]:
        return [
            e
            async for e in stream_chat(
                CONFIG,
                [ChatMessage(role="user", content="hi")],
                provider_factory=lambda *a, **k: CutOffProvider(),
                toolbox=None,
            )
        ]

    events = asyncio.run(go())

    assert [e.event for e in events] == ["text", "error", "done"]
    assert events[1].data["code"] == "provider_unavailable"
    assert "cut off" in events[1].data["message"]


def test_without_a_toolbox_tool_calls_are_ignored_and_the_turn_ends() -> None:
    provider = ScriptedProvider([[_text("hi"), _turn(_call(), stop="tool_use")]])

    events = _run(provider, None)

    assert [e.event for e in events] == ["text", "usage"]


# -- Toolbox ----------------------------------------------------------------


def _execute(box: Toolbox, call: ToolCall) -> ToolOutput:
    return asyncio.run(box.execute(call))


def test_unknown_tool_and_invalid_input_are_errors_not_exceptions() -> None:
    box = _toolbox()

    assert _execute(box, ToolCall("1", "nope", {})).is_error
    invalid = _execute(box, ToolCall("2", "echo", {"value": 1, "extra": True}))
    assert invalid.is_error and "Invalid input" in invalid.content


def test_handler_exception_is_contained_and_not_leaked() -> None:
    async def boom(ctx: ToolContext, args: Echo) -> ToolOutput:
        raise RuntimeError("db password=hunter2hunter2 exploded")

    out = _execute(_toolbox(boom), _call())

    assert out.is_error
    assert "hunter2" not in out.content and "exploded" not in out.content


def test_output_is_redacted_and_truncated() -> None:
    async def leaky(ctx: ToolContext, args: Echo) -> ToolOutput:
        return ToolOutput("enable secret 5 topsecret123\n" + "x" * (MAX_TOOL_OUTPUT_CHARS + 50))

    out = _execute(_toolbox(leaky), _call())

    assert "topsecret123" not in out.content
    assert "[output truncated: showed" in out.content and out.truncated
    assert len(out.content) <= MAX_TOOL_OUTPUT_CHARS + 200


def test_tool_spec_is_a_json_schema_object() -> None:
    spec = _toolbox().specs()[0]

    assert spec.input_schema["type"] == "object"
    assert spec.input_schema["properties"]["value"]["type"] == "string"
    assert spec.input_schema["additionalProperties"] is False


class _Section(BaseModel):
    title: str
    rows: int | None = None


class _Outline(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    sections: list[_Section]


def _schema_titles(node: Any, in_properties: bool = False) -> list[str]:
    """Every ``title`` annotation keyword (not a property that happens to be called title)."""
    found: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "title" and not in_properties and isinstance(value, str):
                found.append(value)
            found += _schema_titles(value, in_properties=key == "properties")
    elif isinstance(node, list):
        for item in node:
            found += _schema_titles(item)
    return found


def test_tool_spec_drops_the_schema_titles_but_keeps_a_property_called_title() -> None:
    """WP-15 (D6-a, trim): pydantic's ``title`` keywords only repeat the property and model names,
    ≈ 13k characters on every request with every permission. A field named ``title`` stays."""

    async def handler(ctx: ToolContext, args: _Outline) -> ToolOutput:
        return ToolOutput("ok")

    spec = Tool("outline", "d", _Outline, handler).spec
    schema = spec.input_schema

    assert _schema_titles(schema) == []
    assert schema["required"] == ["title", "sections"]
    assert schema["properties"]["title"]["type"] == "string"
    section = schema["properties"]["sections"]["items"]
    assert set(section["properties"]) == {"title", "rows"}
    assert section["properties"]["title"]["type"] == "string"


def test_usage_is_reported_before_a_turn_that_then_fails() -> None:
    provider = ScriptedProvider([[_text("cut"), _turn(stop="max_tokens", i=50, o=16000)]])
    events: list[ChatEvent] = []

    async def go() -> None:
        async for event in run_agent(
            provider=provider,
            model="m",
            system="s",
            messages=[ChatMessage(role="user", content="hi")],
            toolbox=None,
        ):
            events.append(event)

    with pytest.raises(ProviderRequestError):
        asyncio.run(go())

    assert events[-1].event == "usage"
    assert events[-1].data == {"input_tokens": 50, "output_tokens": 16000}


# -- per-surface budget (doc/AI_TOOL_CHAIN.md §6.4) ----------------------------------------------


def _run_budget(provider: ScriptedProvider, budget, clock=None) -> list[ChatEvent]:
    kwargs = {"clock": clock} if clock is not None else {}

    async def go() -> list[ChatEvent]:
        return [
            e
            async for e in run_agent(
                provider=provider,
                model="m",
                system="s",
                messages=[ChatMessage(role="user", content="hi")],
                toolbox=_toolbox(),
                budget=budget,
                **kwargs,
            )
        ]

    return asyncio.run(go())


def _looping(n: int, **turn_kwargs: Any) -> ScriptedProvider:
    return ScriptedProvider(
        [[_turn(_call(f"t{i}"), stop="tool_use", **turn_kwargs)] for i in range(n)]
    )


def test_budget_raises_the_step_cap_for_one_surface() -> None:
    from services.ai_assistant.agent_loop import RunBudget

    provider = ScriptedProvider(
        [[_turn(_call(f"t{i}"), stop="tool_use")] for i in range(12)] + [[_turn()]]
    )

    events = _run_budget(provider, RunBudget(max_tool_steps=12))

    assert len(provider.calls) == 13
    assert not [e for e in events if e.event == "error"]


def test_budget_step_cap_is_clamped_to_the_hard_ceiling() -> None:
    from services.ai_assistant.agent_loop import HARD_MAX_TOOL_STEPS, RunBudget

    assert RunBudget(max_tool_steps=10_000).max_tool_steps == HARD_MAX_TOOL_STEPS
    with pytest.raises(ValueError):
        RunBudget(max_tool_steps=0)


def test_token_budget_stops_before_the_next_tool_round() -> None:
    from services.ai_assistant.agent_loop import RunBudget

    provider = _looping(5, i=600, o=0)

    with pytest.raises(ProviderRequestError, match="token"):
        _run_budget(provider, RunBudget(max_tool_steps=10, max_total_tokens=1000))

    # Turn 1 (600) is within budget, turn 2 (1200) is not: the second tool is never run.
    assert len(provider.calls) == 2


def test_time_budget_stops_the_loop() -> None:
    from services.ai_assistant.agent_loop import RunBudget

    ticks = iter([0.0, 1.0, 100.0, 200.0, 300.0, 400.0])
    provider = _looping(5)

    with pytest.raises(ProviderRequestError, match="too long"):
        _run_budget(
            provider,
            RunBudget(max_tool_steps=10, max_seconds=50),
            clock=lambda: next(ticks),
        )

    assert len(provider.calls) < 5


# -- the time budget covers tools and the next model call too (review 2026-11-01, finding 1) ------


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_time_budget_stops_before_the_model_call_that_follows_slow_tools() -> None:
    from services.ai_assistant.agent_loop import RunBudget

    clock = _Clock()

    async def slow(ctx: ToolContext, args: Echo) -> ToolOutput:
        clock.now += 100  # the tool itself eats the budget
        return ToolOutput("late")

    provider = ScriptedProvider([[_turn(_call("t0"), stop="tool_use")], [_text("never asked for")]])

    async def go() -> list[ChatEvent]:
        return [
            e
            async for e in run_agent(
                provider=provider,
                model="m",
                system="s",
                messages=[ChatMessage(role="user", content="hi")],
                toolbox=_toolbox(slow),
                budget=RunBudget(max_tool_steps=5, max_seconds=50),
                clock=clock,
            )
        ]

    with pytest.raises(ProviderRequestError, match="too long"):
        asyncio.run(go())

    assert len(provider.calls) == 1  # no second model call after the deadline passed


def test_time_budget_does_not_start_the_next_tool_of_a_batch_after_the_deadline() -> None:
    from services.ai_assistant.agent_loop import RunBudget

    clock = _Clock()
    ran: list[str] = []

    async def slow(ctx: ToolContext, args: Echo) -> ToolOutput:
        ran.append(args.value)
        clock.now += 100
        return ToolOutput("x")

    provider = ScriptedProvider(
        [[_turn(_call("a", value="1"), _call("b", value="2"), stop="tool_use")]]
    )

    async def go() -> None:
        async for _ in run_agent(
            provider=provider,
            model="m",
            system="s",
            messages=[ChatMessage(role="user", content="hi")],
            toolbox=_toolbox(slow),
            budget=RunBudget(max_tool_steps=5, max_seconds=50),
            clock=clock,
        ):
            pass

    with pytest.raises(ProviderRequestError, match="too long"):
        asyncio.run(go())

    assert ran == ["1"]


def test_time_budget_cancels_a_tool_that_outlives_it() -> None:
    from services.ai_assistant.agent_loop import RunBudget

    async def hangs(ctx: ToolContext, args: Echo) -> ToolOutput:
        await asyncio.sleep(30)
        return ToolOutput("never")

    provider = ScriptedProvider([[_turn(_call("t0"), stop="tool_use")]])

    async def go() -> None:
        async for _ in run_agent(
            provider=provider,
            model="m",
            system="s",
            messages=[ChatMessage(role="user", content="hi")],
            toolbox=_toolbox(hangs),
            budget=RunBudget(max_tool_steps=5, max_seconds=0.2),
        ):
            pass

    with pytest.raises(ProviderRequestError, match="too long"):
        asyncio.run(asyncio.wait_for(go(), timeout=10))


def test_time_budget_is_reached_at_exactly_max_seconds() -> None:
    from services.ai_assistant.agent_loop import RunBudget

    clock = _Clock()

    async def exact(ctx: ToolContext, args: Echo) -> ToolOutput:
        clock.now += 50
        return ToolOutput("x")

    provider = ScriptedProvider([[_turn(_call("t0"), stop="tool_use")], [_turn()]])

    async def go() -> None:
        async for _ in run_agent(
            provider=provider,
            model="m",
            system="s",
            messages=[ChatMessage(role="user", content="hi")],
            toolbox=_toolbox(exact),
            budget=RunBudget(max_tool_steps=5, max_seconds=50),
            clock=clock,
        ):
            pass

    with pytest.raises(ProviderRequestError, match="too long"):
        asyncio.run(go())


# -- timing log: where the time of a turn went ----------------------------------------------------

LOGGER = "services.ai_assistant.agent_loop"


class _TickingProvider(ScriptedProvider):
    """A model that takes ``seconds`` of the fake clock for every call."""

    def __init__(self, responses, clock: _Clock, seconds: float) -> None:
        super().__init__(responses)
        self.clock = clock
        self.seconds = seconds

    async def stream(self, **kwargs):
        self.clock.now += self.seconds
        async for event in super().stream(**kwargs):
            yield event


def _run_timed(provider, clock, handler=None, budget=None, toolbox=True):
    from services.ai_assistant.agent_loop import DEFAULT_BUDGET

    async def go() -> list[ChatEvent]:
        return [
            e
            async for e in run_agent(
                provider=provider,
                model="m",
                system="s",
                messages=[ChatMessage(role="user", content="hi")],
                toolbox=_toolbox(handler) if toolbox else None,
                budget=budget or DEFAULT_BUDGET,
                clock=clock,
            )
        ]

    return asyncio.run(go())


def test_a_finished_turn_logs_where_the_time_went(caplog) -> None:
    clock = _Clock()

    async def tool(ctx: ToolContext, args: Echo) -> ToolOutput:
        clock.now += 4
        return ToolOutput("SECRET-RESULT")

    provider = _TickingProvider(
        [[_turn(_call("t1"), stop="tool_use", i=10, o=5)], [_text("done"), _turn(i=20, o=7)]],
        clock,
        seconds=10,
    )
    with caplog.at_level("INFO", logger=LOGGER):
        _run_timed(provider, clock, tool)

    (record,) = [r for r in caplog.records if r.name == LOGGER]
    text = record.getMessage()
    assert record.levelname == "INFO"
    assert "elapsed=24.0s" in text and "model=20.0s" in text and "tools=4.0s" in text
    assert "model=10.0s" in text and "tool:echo=4.0s" in text
    assert "tokens=42" in text  # 10 + 5 + 20 + 7: what the question cost
    assert "SECRET-RESULT" not in text and "hi" not in text.split("steps=")[1]


def test_running_out_of_time_logs_a_warning_with_the_slow_step(caplog) -> None:
    from services.ai_assistant.agent_loop import RunBudget

    clock = _Clock()

    async def slow(ctx: ToolContext, args: Echo) -> ToolOutput:
        clock.now += 100
        return ToolOutput("late")

    provider = _TickingProvider([[_turn(_call("t0"), stop="tool_use")], [_text("x")]], clock, 5)
    with caplog.at_level("INFO", logger=LOGGER):
        with pytest.raises(ProviderRequestError, match="too long"):
            _run_timed(provider, clock, slow, RunBudget(max_tool_steps=5, max_seconds=50))

    (record,) = [r for r in caplog.records if r.name == LOGGER]
    text = record.getMessage()
    assert record.levelname == "WARNING"
    assert "time budget" in text and "limit=50s" in text
    assert "tool:echo=100.0s" in text and "model=5.0s" in text


def test_a_tool_cancelled_at_the_deadline_is_named_in_the_log(caplog) -> None:
    from services.ai_assistant.agent_loop import RunBudget

    async def never(ctx: ToolContext, args: Echo) -> ToolOutput:
        await asyncio.sleep(10)
        return ToolOutput("unreachable")

    provider = ScriptedProvider([[_turn(_call("t0"), stop="tool_use")]])
    with caplog.at_level("INFO", logger=LOGGER):
        with pytest.raises(ProviderRequestError, match="too long"):
            _run_budget_with_handler(provider, never, RunBudget(max_tool_steps=5, max_seconds=0.05))

    text = [r for r in caplog.records if r.name == LOGGER][0].getMessage()
    assert "time budget" in text and "tool:echo=" in text


def _run_budget_with_handler(provider, handler, budget) -> list[ChatEvent]:
    async def go() -> list[ChatEvent]:
        return [
            e
            async for e in run_agent(
                provider=provider,
                model="m",
                system="s",
                messages=[ChatMessage(role="user", content="hi")],
                toolbox=_toolbox(handler),
                budget=budget,
            )
        ]

    return asyncio.run(go())


def test_the_step_and_token_limits_log_their_reason(caplog) -> None:
    from services.ai_assistant.agent_loop import RunBudget

    with caplog.at_level("INFO", logger=LOGGER), pytest.raises(ProviderRequestError):
        _run_budget(_looping(5), RunBudget(max_tool_steps=2))
    with caplog.at_level("INFO", logger=LOGGER), pytest.raises(ProviderRequestError):
        _run_budget(_looping(5, i=500, o=500), RunBudget(max_tool_steps=9, max_total_tokens=1000))

    reasons = [r.getMessage() for r in caplog.records if r.name == LOGGER]
    assert any("tool step limit" in m for m in reasons)
    assert any("token budget" in m for m in reasons)
    assert all(r.levelname == "WARNING" for r in caplog.records if r.name == LOGGER)


def test_a_tool_name_from_the_model_cannot_break_the_log_line(caplog) -> None:
    clock = _Clock()
    provider = _TickingProvider(
        [[_turn(ToolCall(id="t", name="bad\nname FAKE entry=1", input={}), stop="tool_use")],
         [_text("ok"), _turn()]],
        clock,
        seconds=1,
    )
    with caplog.at_level("INFO", logger=LOGGER):
        _run_timed(provider, clock)

    text = [r for r in caplog.records if r.name == LOGGER][0].getMessage()
    assert "\n" not in text
    assert "tool:bad?name?FAKE?entry?1=" in text


def test_a_turn_without_tools_still_logs_its_model_time(caplog) -> None:
    clock = _Clock()
    provider = _TickingProvider([[_text("hello"), _turn(i=3, o=4)]], clock, seconds=7)
    with caplog.at_level("INFO", logger=LOGGER):
        _run_timed(provider, clock, toolbox=False)

    text = [r for r in caplog.records if r.name == LOGGER][0].getMessage()
    assert "model=7.0s" in text and "tools=0.0s" in text and "tokens=7" in text


def test_token_budget_message_names_the_numbers_and_where_to_change_it() -> None:
    from services.ai_assistant.agent_loop import RunBudget

    with pytest.raises(ProviderRequestError) as info:
        _run_budget(_looping(5, i=600, o=0), RunBudget(max_tool_steps=10, max_total_tokens=1000))

    assert "1,200 of 1,000" in info.value.message
    assert "settings" in info.value.message


def test_every_model_call_logs_its_own_and_the_running_token_count(caplog) -> None:
    from services.ai_assistant.agent_loop import RunBudget

    with caplog.at_level("INFO", logger=LOGGER + ".calls"), pytest.raises(ProviderRequestError):
        _run_budget(_looping(5, i=600, o=7), RunBudget(max_tool_steps=10, max_total_tokens=1000))

    lines = [r.getMessage() for r in caplog.records if r.name == LOGGER + ".calls"]
    assert len(lines) == 2
    assert "step=0 input=600 output=7 total=607 limit=1000" in lines[0]
    assert "step=1 input=600 output=7 total=1214 limit=1000" in lines[1]


# -- the time budget also covers a model call that streams (AT2-03, D6-c) ----------------------


class _StallingProvider:
    """Streams ``before`` text deltas, then waits far longer than any budget."""

    def __init__(self, before: int = 0) -> None:
        self.before = before
        self.cleaned = False

    async def stream(self, **kwargs):
        try:
            for i in range(self.before):
                yield _text(f"part{i} ")
            await asyncio.sleep(60)
            yield _turn(stop="end_turn")
        finally:
            self.cleaned = True


def _stall(provider: _StallingProvider, seconds: float) -> list[ChatEvent]:
    from services.ai_assistant.agent_loop import RunBudget

    events: list[ChatEvent] = []

    async def go() -> None:
        async for event in run_agent(
            provider=provider,
            model="m",
            system="s",
            messages=[ChatMessage(role="user", content="hi")],
            toolbox=None,
            budget=RunBudget(max_tool_steps=5, max_seconds=seconds),
        ):
            events.append(event)

    with pytest.raises(ProviderRequestError, match="too long"):
        asyncio.run(asyncio.wait_for(go(), timeout=10))
    return events


def test_a_model_call_that_never_answers_is_cut_by_the_time_budget() -> None:
    provider = _StallingProvider()

    _stall(provider, 0.2)

    assert provider.cleaned  # the stream was closed, not abandoned


def test_a_model_call_that_stalls_after_some_text_is_cut_too() -> None:
    provider = _StallingProvider(before=2)

    events = _stall(provider, 0.2)

    assert [e.data["text"] for e in events if e.event == "text"] == ["part0 ", "part1 "]
    assert provider.cleaned


def test_every_surface_has_the_same_300_second_turn_limit() -> None:
    from services.ai_assistant.agent_loop import DEFAULT_BUDGET, MAX_TURN_SECONDS
    from services.ai_assistant.surfaces import GENERAL_BUDGET

    assert MAX_TURN_SECONDS == 300
    assert DEFAULT_BUDGET.max_seconds == MAX_TURN_SECONDS
    assert GENERAL_BUDGET.max_seconds == MAX_TURN_SECONDS


def test_a_turn_the_client_abandons_closes_the_model_stream_at_once() -> None:
    provider = _StallingProvider(before=1)

    async def go() -> None:
        turn = run_agent(
            provider=provider,
            model="m",
            system="s",
            messages=[ChatMessage(role="user", content="hi")],
            toolbox=None,
        )
        first = await turn.__anext__()
        assert first.event == "text"
        await turn.aclose()  # Stop pressed, tab closed
        assert provider.cleaned

    asyncio.run(asyncio.wait_for(go(), timeout=10))


# -- the activity label travels with every tool event (D7-c) -----------------------------------


def test_every_tool_event_carries_the_label_the_backend_chose() -> None:
    from services.ai_assistant.tool_labels import FALLBACK_LABEL, tool_label

    provider = ScriptedProvider(
        [
            [_turn(_call("t1", name="echo"), _call("t2", name="ghost\nname"), stop="tool_use")],
            [_text("ok"), _turn()],
        ]
    )

    events = [e for e in _run(provider, _toolbox()) if e.event == "tool"]

    assert [(e.data["name"], e.data["status"]) for e in events] == [
        ("echo", "running"),
        ("echo", "done"),
        ("ghost\nname", "running"),
        ("ghost\nname", "error"),
    ]
    assert [e.data["label"] for e in events[:2]] == [tool_label("echo")] * 2
    # A name the model made up is never turned into label text.
    assert [e.data["label"] for e in events[2:]] == [FALLBACK_LABEL] * 2


# -- the loop's own bookkeeping (pinned when run_agent was split into helpers) -----------------


def test_a_model_call_that_ends_without_a_closing_event_is_unavailable() -> None:
    provider = ScriptedProvider([[_text("only text, then the stream just ends")]])

    with pytest.raises(ProviderUnavailableError, match="no response"):
        _run(provider, _toolbox())


def test_a_later_call_without_a_closing_event_does_not_reuse_the_earlier_one() -> None:
    provider = ScriptedProvider(
        [[_turn(_call("t0"), stop="tool_use")], [_text("then the stream just ends")]]
    )

    with pytest.raises(ProviderUnavailableError, match="no response"):
        _run(provider, _toolbox())

    assert len(provider.calls) == 2


def test_each_assistant_message_holds_only_the_text_of_its_own_step() -> None:
    provider = ScriptedProvider(
        [
            [_text("A"), _turn(_call("t0"), stop="tool_use")],
            [_text("B"), _turn(_call("t1"), stop="tool_use")],
            [_text("C"), _turn()],
        ]
    )

    _run(provider, _toolbox())

    assistant = [m.content for m in provider.calls[2]["messages"] if m.role == "assistant"]
    assert assistant == ["A", "B"]


def test_a_turn_that_spends_exactly_the_token_budget_may_continue() -> None:
    from services.ai_assistant.agent_loop import RunBudget

    provider = ScriptedProvider([[_turn(_call("t0"), stop="tool_use", i=600, o=400)], [_turn()]])

    _run_budget(provider, RunBudget(max_tool_steps=5, max_total_tokens=1000))

    assert len(provider.calls) == 2  # 1000 of 1000 is within the budget; 1001 would not be

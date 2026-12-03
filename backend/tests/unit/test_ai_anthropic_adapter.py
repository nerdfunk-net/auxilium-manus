"""AnthropicProvider tool-use plumbing against real SDK message types (no network)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from anthropic.types import Message, TextBlock, ToolUseBlock, Usage

from services.ai_assistant.providers.anthropic_provider import AnthropicProvider, _to_api_message
from services.ai_assistant.providers.base import (
    ChatMessage,
    ProviderUnavailableError,
    StreamEvent,
    ToolCall,
    ToolResult,
    ToolSpec,
)


class FakeStream:
    def __init__(self, message: Message, deltas: list[str]) -> None:
        self._message = message
        self._deltas = deltas

    async def __aenter__(self) -> FakeStream:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    @property
    def text_stream(self):
        async def gen():
            for delta in self._deltas:
                yield delta

        return gen()

    async def get_final_message(self) -> Message:
        return self._message


def _message(stop_reason: str, content: list[Any]) -> Message:
    return Message(
        id="msg_1",
        type="message",
        role="assistant",
        model="claude-haiku-5-5",
        content=content,
        stop_reason=stop_reason,
        stop_sequence=None,
        usage=Usage(input_tokens=11, output_tokens=7),
    )


def _provider_with(message: Message, deltas: list[str], captured: dict[str, Any]):
    provider = AnthropicProvider("sk-ant-test")

    def fake_stream(**kwargs: Any) -> FakeStream:
        captured.update(kwargs)
        return FakeStream(message, deltas)

    provider._client.messages.stream = fake_stream  # type: ignore[method-assign]
    return provider


def _collect(provider: AnthropicProvider, **kwargs: Any) -> list[StreamEvent]:
    async def go() -> list[StreamEvent]:
        return [
            e
            async for e in provider.stream(
                model="claude-haiku-5-5", system="s", max_tokens=100, **kwargs
            )
        ]

    return asyncio.run(go())


def test_tool_use_turn_yields_tool_calls_raw_blocks_and_usage() -> None:
    content = [
        TextBlock(type="text", text="Let me look."),
        ToolUseBlock(type="tool_use", id="tu_1", name="get_template", input={"template_id": 7}),
    ]
    captured: dict[str, Any] = {}
    provider = _provider_with(_message("tool_use", content), ["Let me look."], captured)
    tool = ToolSpec("get_template", "d", {"type": "object", "properties": {}})

    events = _collect(provider, messages=[ChatMessage(role="user", content="hi")], tools=[tool])

    assert [e.type for e in events] == ["text", "turn"]
    turn = events[1]
    assert turn.stop_reason == "tool_use"
    assert turn.tool_calls == (ToolCall("tu_1", "get_template", {"template_id": 7}),)
    assert turn.raw == content
    assert (turn.input_tokens, turn.output_tokens) == (11, 7)
    assert captured["tools"] == [
        {
            "name": "get_template",
            "description": "d",
            "input_schema": tool.input_schema,
            "cache_control": {"type": "ephemeral"},
        }
    ]


# -- prompt caching (D6-a, AT2-04) ------------------------------------------------------------


def test_the_tools_and_the_system_prompt_are_the_cached_prefix() -> None:
    """Tools render before the system prompt: a breakpoint on the last tool and one on the system
    block cache the fixed part every call of a chat turn re-sends; the messages are not marked."""
    captured: dict[str, Any] = {}
    provider = _provider_with(
        _message("end_turn", [TextBlock(type="text", text="hi")]), ["hi"], captured
    )
    tools = [ToolSpec(name, "d", {"type": "object", "properties": {}}) for name in ("a", "b", "c")]

    _collect(provider, messages=[ChatMessage(role="user", content="hi")], tools=tools)

    assert [t.get("cache_control") for t in captured["tools"]] == [
        None,
        None,
        {"type": "ephemeral"},
    ]
    assert captured["system"] == [
        {"type": "text", "text": "s", "cache_control": {"type": "ephemeral"}}
    ]
    assert "cache_control" not in captured
    assert all("cache_control" not in str(m) for m in captured["messages"])


def test_without_tools_only_the_system_prompt_is_marked() -> None:
    captured: dict[str, Any] = {}
    provider = _provider_with(
        _message("end_turn", [TextBlock(type="text", text="hi")]), ["hi"], captured
    )

    _collect(provider, messages=[ChatMessage(role="user", content="hi")])

    assert captured["system"][0]["cache_control"] == {"type": "ephemeral"}


def test_the_request_carries_the_model_the_token_limit_and_the_conversation() -> None:
    captured: dict[str, Any] = {}
    provider = _provider_with(
        _message("end_turn", [TextBlock(type="text", text="hi")]), ["hi"], captured
    )

    _collect(provider, messages=[ChatMessage(role="user", content="hello")])

    assert captured["model"] == "claude-haiku-5-5"
    assert captured["max_tokens"] == 100
    assert captured["messages"] == [{"role": "user", "content": "hello"}]


def test_an_empty_system_prompt_is_sent_unmarked() -> None:
    captured: dict[str, Any] = {}
    provider = _provider_with(
        _message("end_turn", [TextBlock(type="text", text="hi")]), ["hi"], captured
    )

    async def go() -> None:
        async for _ in provider.stream(
            model="m", system="", max_tokens=10, messages=[ChatMessage(role="user", content="x")]
        ):
            pass

    asyncio.run(go())

    assert captured["system"] == ""


def test_cached_input_counts_toward_the_token_budget() -> None:
    """A cache read or write is billed input: the turn reports the whole prompt, so caching does
    not stretch the per-turn budget (it counted the whole prompt before caching too)."""
    message = _message("end_turn", [TextBlock(type="text", text="hi")]).model_copy(
        update={
            "usage": Usage(
                input_tokens=11,
                output_tokens=7,
                cache_creation_input_tokens=100,
                cache_read_input_tokens=900,
            )
        }
    )
    provider = _provider_with(message, ["hi"], {})

    turn = _collect(provider, messages=[ChatMessage(role="user", content="hi")])[-1]

    assert (turn.input_tokens, turn.output_tokens) == (1011, 7)


def test_no_tools_means_no_tools_key_in_the_request() -> None:
    captured: dict[str, Any] = {}
    provider = _provider_with(
        _message("end_turn", [TextBlock(type="text", text="hi")]), ["hi"], captured
    )

    _collect(provider, messages=[ChatMessage(role="user", content="hi")])

    assert "tools" not in captured


def test_refusal_stop_reason_is_an_error() -> None:
    import pytest

    from services.ai_assistant.providers.base import ProviderRefusalError

    provider = _provider_with(_message("refusal", []), [], {})

    with pytest.raises(ProviderRefusalError):
        _collect(provider, messages=[ChatMessage(role="user", content="hi")])


def test_assistant_raw_blocks_and_tool_results_are_sent_back_correctly() -> None:
    raw = [ToolUseBlock(type="tool_use", id="tu_1", name="x", input={})]
    assistant = ChatMessage(role="assistant", content="t", tool_calls=(), raw=raw)
    results = ChatMessage(role="user", tool_results=(ToolResult("tu_1", "out", is_error=True),))

    assert _to_api_message(assistant) == {"role": "assistant", "content": raw}
    assert _to_api_message(results) == {
        "role": "user",
        "content": [
            {"type": "tool_result", "tool_use_id": "tu_1", "content": "out", "is_error": True}
        ],
    }
    assert _to_api_message(ChatMessage(role="user", content="plain")) == {
        "role": "user",
        "content": "plain",
    }


def test_missing_message_stop_is_an_error() -> None:
    # A message that never saw message_stop has no stop reason.
    message = Message(
        id="msg_1",
        type="message",
        role="assistant",
        model="claude-haiku-5-5",
        content=[TextBlock(type="text", text="par")],
        stop_reason=None,
        stop_sequence=None,
        usage=Usage(input_tokens=1, output_tokens=1),
    )
    provider = _provider_with(message, ["par"], {})

    with pytest.raises(ProviderUnavailableError, match="cut off"):
        _collect(provider, messages=[ChatMessage(role="user", content="hi")])


# -- the same errors and the same retries as the httpx adapters (AT2-08, D10-b) ---------------


def _status_error(status: int):
    import anthropic
    import httpx2

    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx2.Response(status, request=request)
    return anthropic.APIStatusError("raw body sk-ant-leak", response=response, body=None)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 407, 413, 429, 500, 503, 529])
def test_a_status_error_is_worded_like_the_httpx_adapters(status: int) -> None:
    from services.ai_assistant.providers.anthropic_provider import map_anthropic_error
    from services.ai_assistant.providers.http_common import error_for_status

    mapped = map_anthropic_error(_status_error(status))
    expected = error_for_status(status)

    assert (type(mapped), mapped.message) == (type(expected), expected.message)
    assert "sk-ant-leak" not in mapped.message


class _ScriptedClient:
    """``messages.stream`` fails (or answers) once per scripted entry."""

    def __init__(self, script: list[Any]) -> None:
        self.script = list(script)
        self.calls = 0
        self.sleeps: list[float] = []

    def stream(self, **_kwargs: Any):
        self.calls += 1
        entry = self.script.pop(0)
        if isinstance(entry, Exception):
            return _Failing(entry)
        return entry


class _Failing:
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def __aenter__(self):
        raise self.error

    async def __aexit__(self, *_exc: object) -> None:
        return None


def _scripted(script: list[Any], monkeypatch: pytest.MonkeyPatch):
    client = _ScriptedClient(script)

    async def no_wait(seconds: float) -> None:
        client.sleeps.append(seconds)

    monkeypatch.setattr("services.ai_assistant.providers.anthropic_provider.asyncio.sleep", no_wait)
    provider = AnthropicProvider("sk-ant-test")
    provider._client.messages = client  # type: ignore[assignment]
    return provider, client


_HI = [ChatMessage(role="user", content="hi")]


def _ok() -> FakeStream:
    return FakeStream(_message("end_turn", [TextBlock(type="text", text="hi")]), ["hi"])


def test_the_sdk_does_not_retry_on_its_own() -> None:
    assert AnthropicProvider("sk-ant-test")._client.max_retries == 0


def test_a_transient_server_error_is_retried_before_any_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider, client = _scripted([_status_error(503), _status_error(500), _ok()], monkeypatch)

    events = _collect(provider, messages=_HI)

    assert client.calls == 3
    assert client.sleeps == [1.0, 2.0]  # the httpx adapters' delays
    assert [e.text for e in events if e.type == "text"] == ["hi"]


def test_a_dropped_connection_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    import anthropic
    import httpx2

    error = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x"))
    provider, client = _scripted([error, _ok()], monkeypatch)

    _collect(provider, messages=_HI)

    assert client.calls == 2


@pytest.mark.parametrize("status", [429, 400, 401, 404])
def test_other_errors_are_not_retried(status: int, monkeypatch: pytest.MonkeyPatch) -> None:
    from services.ai_assistant.providers.base import ProviderError

    provider, client = _scripted([_status_error(status), _ok()], monkeypatch)

    with pytest.raises(ProviderError):
        _collect(provider, messages=_HI)

    assert client.calls == 1


def test_the_retries_are_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.ai_assistant.providers.http_common import RETRY_DELAYS_SECONDS

    attempts = len(RETRY_DELAYS_SECONDS) + 1
    provider, client = _scripted([_status_error(503)] * (attempts + 2), monkeypatch)

    with pytest.raises(ProviderUnavailableError):
        _collect(provider, messages=_HI)

    assert client.calls == attempts


def test_an_error_after_text_was_sent_is_never_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Breaks(FakeStream):
        @property
        def text_stream(self):
            async def gen():
                yield "partial"
                raise _status_error(503)

            return gen()

    provider, client = _scripted([_Breaks(_message("end_turn", []), []), _ok()], monkeypatch)

    with pytest.raises(ProviderUnavailableError):
        _collect(provider, messages=_HI)

    assert client.calls == 1

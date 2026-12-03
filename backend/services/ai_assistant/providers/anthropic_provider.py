"""Anthropic adapter (official SDK). Maps SDK errors to provider-neutral ``ProviderError``s."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Sequence
from typing import Any

import anthropic

from services.ai_assistant.providers.base import (
    ChatMessage,
    ProviderError,
    ProviderRefusalError,
    ProviderUnavailableError,
    StreamEvent,
    ToolCall,
    ToolSpec,
)
from services.ai_assistant.providers.http_common import (
    RETRY_DELAYS_SECONDS,
    RETRYABLE_STATUSES,
    error_for_status,
)
from services.ai_assistant.providers.proxy import ProxyConfig, httpx_client_options

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 120.0
API_URL = "https://api.anthropic.com"
# Prompt caching (D6-a, AT2-04): the tool specs and the system prompt are the same on every call of
# a chat turn (up to 17 in Ask the Net), so they are marked as the cached prefix. Tools render
# before the system prompt; one breakpoint on the last tool and one on the system block (2 of 4).
# The 5-minute TTL: the calls of one turn are seconds apart, and every read refreshes it.
_CACHE = {"type": "ephemeral"}


def map_anthropic_error(exc: Exception) -> ProviderError:
    """Translate an SDK exception; the raw API body is deliberately never echoed.

    A status error is worded by ``http_common.error_for_status`` like the httpx adapters, so the
    three providers answer the same HTTP status with the same sentence (AT2-08).
    """
    if isinstance(exc, anthropic.APITimeoutError | anthropic.APIConnectionError):
        return ProviderUnavailableError("Could not reach the provider")
    if isinstance(exc, anthropic.APIStatusError):
        return error_for_status(exc.status_code)
    return ProviderUnavailableError("The provider request failed")


def _is_transient(exc: Exception) -> bool:
    """A failure worth one more try before any output was sent (the httpx adapters' rule)."""
    if isinstance(exc, anthropic.APIConnectionError):  # includes timeouts
        return True
    return isinstance(exc, anthropic.APIStatusError) and exc.status_code in RETRYABLE_STATUSES


def _to_api_message(message: ChatMessage) -> dict[str, Any]:
    if message.role == "assistant" and message.raw is not None:
        # Echo the provider's own blocks (incl. thinking) unchanged when continuing a tool turn.
        return {"role": "assistant", "content": message.raw}
    if message.tool_results:
        return {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": result.tool_use_id,
                    "content": result.content,
                    "is_error": result.is_error,
                }
                for result in message.tool_results
            ],
        }
    return {"role": message.role, "content": message.content}


def _to_api_tool(tool: ToolSpec) -> dict[str, Any]:
    return {
        "name": tool.name,
        "description": tool.description,
        "input_schema": tool.input_schema,
    }


def _cached_tools(tools: Sequence[ToolSpec]) -> list[dict[str, Any]]:
    """The tool list with a cache breakpoint on its last entry (the end of the tools prefix)."""
    api_tools = [_to_api_tool(t) for t in tools]
    return [*api_tools[:-1], {**api_tools[-1], "cache_control": _CACHE}]


def _billed_input_tokens(usage: Any) -> int:
    """Input the budget counts: uncached input plus cache writes and reads. ``input_tokens`` alone
    is only the uncached remainder once a prefix is cached; every part of it is billed."""
    return (
        usage.input_tokens
        + (usage.cache_creation_input_tokens or 0)
        + (usage.cache_read_input_tokens or 0)
    )


def _request(
    model: str, system: str, messages: list[ChatMessage], max_tokens: int, tools: Sequence[ToolSpec]
) -> dict[str, Any]:
    request: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        # An empty text block is refused by the API, so an empty prompt stays a plain string.
        "system": [{"type": "text", "text": system, "cache_control": _CACHE}] if system else "",
        "messages": [_to_api_message(m) for m in messages],
    }
    if tools:
        request["tools"] = _cached_tools(tools)
    return request


def _closing_event(final: anthropic.types.Message) -> StreamEvent:
    """The turn that ends a stream, or the error for a refusal or a cut stream."""
    if final.stop_reason == "refusal":
        raise ProviderRefusalError("The provider declined to answer this request")
    if not final.stop_reason:
        # A message without a stop reason never saw message_stop: the stream was cut off.
        logger.warning("Anthropic stream ended without a stop reason")
        raise ProviderUnavailableError("The answer was cut off before it was complete")
    tool_calls = tuple(
        ToolCall(id=block.id, name=block.name, input=dict(block.input))
        for block in final.content
        if block.type == "tool_use"
    )
    return StreamEvent(
        type="turn",
        tool_calls=tool_calls,
        stop_reason=final.stop_reason or "",
        raw=final.content,
        input_tokens=_billed_input_tokens(final.usage),
        output_tokens=final.usage.output_tokens,
    )


class AnthropicProvider:
    def __init__(self, api_key: str, *, proxy: ProxyConfig | None = None) -> None:
        # max_retries=0: the SDK would also retry 429 (and 408/409). Retries are ours, as in the
        # httpx adapters: transient 5xx and dropped connections before output, never 429 (D10-b).
        # The SDK's own client would trust certifi only; ours also trusts the OS store (company CA)
        # and carries the proxy when one is configured. ``close()`` closes it too.
        http_client = anthropic.DefaultAsyncHttpxClient(
            timeout=REQUEST_TIMEOUT_SECONDS, **httpx_client_options(proxy, API_URL)
        )
        self._client = anthropic.AsyncAnthropic(
            api_key=api_key,
            timeout=REQUEST_TIMEOUT_SECONDS,
            http_client=http_client,
            max_retries=0,
        )

    async def aclose(self) -> None:
        await self._client.close()

    async def stream(
        self,
        *,
        model: str,
        system: str,
        messages: list[ChatMessage],
        max_tokens: int,
        tools: Sequence[ToolSpec] = (),
    ) -> AsyncIterator[StreamEvent]:
        request = _request(model, system, messages, max_tokens, tools)
        final = None
        for attempt in range(len(RETRY_DELAYS_SECONDS) + 1):
            sent_text = False
            try:
                async with self._client.messages.stream(**request) as stream:
                    async for text in stream.text_stream:
                        sent_text = True
                        yield StreamEvent(type="text", text=text)
                    final = await stream.get_final_message()
                break
            except ProviderError:
                raise
            except anthropic.AnthropicError as exc:
                # Retried only before any text went out, so a retry can never repeat output.
                if sent_text or not _is_transient(exc) or attempt == len(RETRY_DELAYS_SECONDS):
                    logger.warning("Anthropic request failed: %s", type(exc).__name__)
                    raise map_anthropic_error(exc) from exc
                logger.info("Anthropic request failed (%s); retrying", type(exc).__name__)
                await asyncio.sleep(RETRY_DELAYS_SECONDS[attempt])
        if final is None:  # unreachable: the loop either breaks with a message or raises
            raise ProviderUnavailableError("Could not reach the provider")

        yield _closing_event(final)

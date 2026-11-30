"""Stateless chat turn → stream of neutral events (text / tool / proposal / usage / error / done).

The caller resolves the runtime config (which enforces the enable switch) and builds the
toolbox *before* streaming starts. This generator never holds a database session; tools open
short-lived ones of their own.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from typing import Any

from services.ai_assistant.agent_loop import DEFAULT_BUDGET, RunBudget, run_agent
from services.ai_assistant.audit import AuditContext, TurnAudit
from services.ai_assistant.base_url_policy import BaseUrlPolicyError, validate_proxy_url_async
from services.ai_assistant.events import ChatEvent
from services.ai_assistant.exceptions import AiAssistantError
from services.ai_assistant.prompts import BASE_SYSTEM_PROMPT, CONNECTION_TEST_PROMPT
from services.ai_assistant.providers.base import (
    ChatMessage,
    LlmProvider,
    ProviderError,
    ProviderRequestError,
)
from services.ai_assistant.providers.registry import build_provider
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.settings_service import AiRuntimeConfig
from services.ai_assistant.tools.base import Toolbox

logger = logging.getLogger(__name__)

TEST_MAX_OUTPUT_TOKENS = 64

ProviderFactory = Callable[..., LlmProvider]


__all__ = ["ChatEvent", "check_connection", "redact_history", "stream_chat"]


def redact_history(messages: list[ChatMessage], redactor: Redactor) -> list[ChatMessage]:
    """The client's re-sent history, redacted with the request's redactor (AT3-02).

    The server is stateless, so every turn re-sends earlier questions and answers. They are
    redacted like a saved conversation: a secret pasted into a question, or quoted in an answer
    while content was shared, is not sent to the provider again as is. Using the request's own
    redactor keeps one token table: a value is the same ``__SECRET_n__`` in the prompt, the
    history and the tool results. Raises ``RedactionBudgetExceeded`` like the session builders.
    """
    return [replace(m, content=redactor.redact(m.content)) for m in messages]


async def stream_chat(
    config: AiRuntimeConfig,
    messages: list[ChatMessage],
    *,
    provider_factory: ProviderFactory = build_provider,
    toolbox: Toolbox | None = None,
    system: str = BASE_SYSTEM_PROMPT,
    audit: AuditContext | None = None,
    budget: RunBudget = DEFAULT_BUDGET,
) -> AsyncIterator[ChatEvent]:
    turn = TurnAudit(audit) if audit is not None else None
    try:
        async for event in _stream(config, messages, provider_factory, toolbox, system, budget):
            if turn is not None:
                turn.observe(event)
            yield event
    except GeneratorExit, asyncio.CancelledError:
        # The client went away (Stop, closed tab, dropped connection); the loop ends here and the
        # provider call is cancelled with it.
        if turn is not None:
            turn.outcome = "aborted"
        raise
    finally:
        if turn is not None:
            if toolbox is not None:
                turn.refs = set(toolbox.audit_refs)
            turn.log()


async def _stream(
    config: AiRuntimeConfig,
    messages: list[ChatMessage],
    provider_factory: ProviderFactory,
    toolbox: Toolbox | None,
    system: str,
    budget: RunBudget,
) -> AsyncIterator[ChatEvent]:
    provider: LlmProvider | None = None
    try:
        await _check_proxy_url(config)
        provider = provider_factory(**_provider_kwargs(config))
        async for event in run_agent(
            provider=provider,
            model=config.model,
            system=system,
            messages=messages,
            toolbox=toolbox,
            budget=budget,
        ):
            yield event
    except ProviderError as exc:
        yield ChatEvent("error", {"code": exc.code, "message": exc.message})
    except AiAssistantError as exc:
        yield ChatEvent("error", {"code": exc.code, "message": str(exc)})
    except Exception:
        # Never leak internals to the client; the stack goes to the server log only.
        logger.exception("Unexpected error in AI assistant chat stream")
        yield ChatEvent(
            "error",
            {"code": "internal_error", "message": "The assistant failed unexpectedly"},
        )
    finally:
        await _close(provider)
    yield ChatEvent("done", {})


def _provider_kwargs(config: AiRuntimeConfig) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "provider": config.provider,
        "api_key": config.api_key,
        "base_url": config.base_url,
    }
    # Only passed when set, so a custom provider factory without a ``proxy`` parameter still works.
    if config.proxy is not None:
        kwargs["proxy"] = config.proxy
    return kwargs


async def _check_proxy_url(config: AiRuntimeConfig) -> None:
    """The saved proxy URL is re-checked before every call, like the server URL."""
    if config.proxy is None:
        return
    try:
        await validate_proxy_url_async(config.proxy.url)
    except BaseUrlPolicyError as exc:
        raise ProviderRequestError("The configured proxy URL is not allowed") from exc


async def _close(provider: LlmProvider | None) -> None:
    """Release the provider's connection pool; a failure here must not mask the turn's outcome."""
    close = getattr(provider, "aclose", None)
    if close is None:
        return
    try:
        await close()
    except Exception:
        logger.warning("Closing the AI provider client failed", exc_info=True)


async def check_connection(
    config: AiRuntimeConfig, *, provider_factory: ProviderFactory = build_provider
) -> dict[str, Any]:
    """Cheap request proving the key + model work. Returns ``{ok, code?, message?}``."""
    provider: LlmProvider | None = None
    try:
        await _check_proxy_url(config)
        provider = provider_factory(**_provider_kwargs(config))
        async for _ in provider.stream(
            model=config.model,
            system=BASE_SYSTEM_PROMPT,
            messages=[ChatMessage(role="user", content=CONNECTION_TEST_PROMPT)],
            max_tokens=TEST_MAX_OUTPUT_TOKENS,
        ):
            pass
    except ProviderError as exc:
        return {"ok": False, "code": exc.code, "message": exc.message}
    except AiAssistantError as exc:
        return {"ok": False, "code": exc.code, "message": str(exc)}
    except Exception:
        logger.exception("Unexpected error testing AI assistant connection")
        return {"ok": False, "code": "internal_error", "message": "The connection test failed"}
    finally:
        await _close(provider)
    return {"ok": True}

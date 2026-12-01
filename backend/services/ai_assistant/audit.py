"""Audit trail for assistant turns (doc/ai_integration/AI_ASSISTANT.md §5).

One log line per chat turn: who, which surface, which provider and model, which tools ran, which
data classes were withheld, token usage and the outcome. Never any prompt, tool result or content.
Applied changes are audited separately by the existing ``WorkflowChange`` path.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field

from services.ai_assistant.events import ChatEvent

logger = logging.getLogger("ai_assistant.audit")

# A tool name comes from the model (also one the toolbox refused): only these characters, and at
# most this many, reach a log line, so a name cannot forge or split an audit record (AT2-07).
_UNSAFE_LABEL = re.compile(r"[^A-Za-z0-9_.-]")
_MAX_LABEL = 40


def safe_label(name: str) -> str:
    """``name`` reduced to ``[A-Za-z0-9_.-]`` (others become ``?``), cut to 40 characters."""
    return _UNSAFE_LABEL.sub("?", name)[:_MAX_LABEL]


@dataclass(frozen=True)
class AuditContext:
    user_id: int
    surface: str
    provider: str
    model: str


@dataclass
class TurnAudit:
    """Collects what happened during one turn from the event stream."""

    context: AuditContext
    tools: list[str] = field(default_factory=list)
    withheld: set[str] = field(default_factory=set)
    input_tokens: int = 0
    output_tokens: int = 0
    outcome: str = "ok"
    # Ids of the runs / artifacts / inventories the tools touched (ids only).
    refs: set[str] = field(default_factory=set)

    def observe(self, event: ChatEvent) -> None:
        data = event.data
        if event.event == "tool" and data.get("status") == "running":
            self.tools.append(safe_label(str(data.get("name"))))
        elif event.event == "tool":
            self.withheld.update(str(w) for w in data.get("withheld", []))
        elif event.event == "usage":
            self.input_tokens = int(data.get("input_tokens", 0))
            self.output_tokens = int(data.get("output_tokens", 0))
        elif event.event == "error":
            self.outcome = f"error:{data.get('code', 'unknown')}"

    def log(self) -> None:
        c = self.context
        logger.info(
            "ai_assistant_turn user_id=%s surface=%s provider=%s model=%s tools=%s "
            "withheld=%s refs=%s input_tokens=%s output_tokens=%s outcome=%s",
            c.user_id,
            c.surface,
            c.provider,
            c.model,
            ",".join(self.tools) or "-",
            ",".join(sorted(self.withheld)) or "-",
            ",".join(sorted(self.refs)) or "-",
            self.input_tokens,
            self.output_tokens,
            self.outcome,
        )


def log_device_command(
    *,
    user_id: int,
    device_id: str,
    command_hash: str,
    outcome: str,
    handle: str | None,
) -> None:
    """One line per confirmed device command: ids and a hash of the commands, never content."""
    logger.info(
        "ai_assistant_device_command user_id=%s device_id=%s commands=%s outcome=%s handle=%s",
        user_id,
        device_id,
        command_hash,
        outcome,
        handle or "-",
    )


def log_config_download(*, user_id: int, device: str, handle: str) -> None:
    """One line per config download: who, which device and handle, never the configuration."""
    logger.info(
        "ai_assistant_config_download user_id=%s device=%s handle=%s", user_id, device, handle
    )


def log_file_compare(*, user_id: int, repository: str, file: str, counts: dict[str, int]) -> None:
    """One line per file comparison: who, which repository and file, the counts; never a value."""
    logger.info(
        "ai_assistant_file_compare user_id=%s repository=%s file=%s counts=%s",
        user_id,
        repository,
        file,
        counts,
    )


def log_file_compare_view(*, user_id: int, handle: str) -> None:
    """One line per fetch of a comparison's lists by the card (ids only)."""
    logger.info("ai_assistant_file_compare_view user_id=%s handle=%s", user_id, handle)


def log_dns_lookup(*, query: str, status: str) -> None:
    """One line per DNS lookup: a hash of the query (never the name), so a lookup used to carry
    data out can be matched to a suspect name afterwards."""
    digest = hashlib.sha256(query.strip().lower().encode()).hexdigest()[:16]
    logger.info("ai_assistant_dns_lookup query=%s status=%s", digest, status)

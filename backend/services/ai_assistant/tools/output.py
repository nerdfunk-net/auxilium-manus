"""Shared output helpers of the tools (H1, AT1-05): cap string leaves, encode a redacted object,
gate on data switches, say "not allowed".

Every tool family used to keep a private copy of each of these. The wording of a ``no_access``
sentence stays with its family (tests pin it by text); only the construction is shared here.
"""

from __future__ import annotations

import json
from typing import Any

from services.ai_assistant.data_sharing import DataClass, not_shared_marker
from services.ai_assistant.tools.base import ToolContext, ToolOutput

#: Default bound of one string leaf in a tool answer (characters, before the marker).
MAX_FIELD_CHARS = 500
#: Appended to a string leaf that was cut.
CUT_MARKER = "…"


def cap_strings(value: Any, *, limit: int = MAX_FIELD_CHARS, marker: str = CUT_MARKER) -> Any:
    """``value`` with every string leaf in dicts and lists cut to ``limit`` characters plus
    ``marker``, so one huge field cannot flood the context. Other values are returned as they are.
    """
    if isinstance(value, str):
        return value[:limit] + marker if len(value) > limit else value
    if isinstance(value, dict):
        return {k: cap_strings(v, limit=limit, marker=marker) for k, v in value.items()}
    if isinstance(value, list):
        return [cap_strings(v, limit=limit, marker=marker) for v in value]
    return value


def json_output(ctx: ToolContext, payload: Any, *, truncated: bool = False) -> ToolOutput:
    """The answer for ``payload``: redacted as data (before JSON, so multi-line values are seen
    whole), string leaves capped, then encoded."""
    shaped = cap_strings(ctx.redactor.redact_data(payload))
    return ToolOutput(json.dumps(shaped, default=str, indent=1), truncated=truncated)


def json_text(value: Any) -> str:
    """JSON of a value that needs no redaction or cap (catalogue, names, markers)."""
    return json.dumps(value, default=str, indent=1)


def gate(ctx: ToolContext, *classes: DataClass, indent: int | None = None) -> ToolOutput | None:
    """The not-shared marker of the first of ``classes`` the user has not shared, or ``None``
    when every one is shared. Checked in the order given, before any read."""
    for data_class in classes:
        if not ctx.sharing.allows(data_class):
            return ToolOutput(json.dumps(not_shared_marker(data_class), indent=indent))
    return None


def no_access(sentence: str) -> ToolOutput:
    """The error answer for a missing permission (or an unavailable source), in the family's own
    fixed words."""
    return ToolOutput(sentence, is_error=True)

"""The raw output of a device-command run the user confirmed, loaded for a tool (WP-8, AT7-04).

The neighbour and BGP-learn tools both read "the raw output behind a handle". The model may pass
the handle of the parsed rows the card also shows; those rows point back at the raw output
(``meta.source_handle``), so the loader follows them. Each family classifies the commands itself.
Both loads go through ``load_stored_result``, which adds the audit reference and applies the data
switches to every handle it reads.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from services.ai_assistant.parse_service import PARSED_KIND
from services.ai_assistant.results.access import load_stored_result
from services.ai_assistant.tools.base import ToolContext, ToolOutput


@dataclass(frozen=True)
class DeviceOutput:
    """A confirmed run's stored text, with the commands that produced it."""

    handle: str
    text: str
    meta: dict[str, Any]
    commands: list[str]
    partial: bool


async def load_device_output(
    ctx: ToolContext, handle: str, *, not_output: str, follow_parsed: bool = True
) -> DeviceOutput | ToolOutput:
    """The raw output behind ``handle``, or the answer saying why it cannot be used.

    ``not_output`` is the family's sentence for a handle that is not a device-command output
    (also for a parsed handle that has no usable source, or any handle when ``follow_parsed`` is
    off).
    """
    loaded = await load_stored_result(ctx, handle)
    if isinstance(loaded, ToolOutput):
        return loaded
    meta = loaded.meta or {}
    if follow_parsed and loaded.kind == PARSED_KIND and isinstance(meta.get("source_handle"), str):
        handle = meta["source_handle"]
        loaded = await load_stored_result(ctx, handle)
        if isinstance(loaded, ToolOutput):
            return loaded
        meta = loaded.meta or {}
    commands = meta.get("commands")
    if loaded.kind != "device_command" or loaded.text is None or not isinstance(commands, list):
        return ToolOutput(not_output, is_error=True)
    return DeviceOutput(handle, loaded.text, dict(meta), [str(c) for c in commands], loaded.partial)

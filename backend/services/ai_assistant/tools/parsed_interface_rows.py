"""What the two interface-summary tools share (AT6-02).

``summarize_interface_errors`` and ``summarize_interface_utilization`` read the same parsed rows of
``show interfaces`` and refuse them with the same sentences; the wording is pinned by their tests.
The load (a parsed handle, with interface rows) is here too, so each handler starts at its own work.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from services.ai_assistant.interface_errors import is_interface_row
from services.ai_assistant.parse_service import PARSED_KIND
from services.ai_assistant.results.access import load_stored_result
from services.ai_assistant.tools.base import ToolContext, ToolOutput

MAX_COLUMNS_SHOWN = 60
MAX_CLASH_NAMES = 10

NOT_PARSED_ROWS = (
    "This handle does not hold parsed rows. Run 'show interfaces' with propose_device_command and "
    "parser 'textfsm', or call parse_command_output(handle, 'textfsm') on the stored output, and "
    "use the parsed handle."
)
NO_INTERFACE_ROWS = (
    "The parsed rows have no interface rows (a column 'interface'): the command did not parse, or "
    "it was not 'show interfaces'. Run 'show interfaces' with parser 'textfsm'."
)


def ambiguous_name(names: Sequence[str]) -> str:
    """The refusal when a requested name fits several interface types."""
    shown = ", ".join(names[:MAX_CLASH_NAMES])
    return (
        f"That name fits more than one type of interface ({shown}). Ask the user, or pass "
        "the full interface name."
    )


def no_matching_interface(interfaces_in_output: int) -> str:
    """The refusal when no interface of the output matches the requested name."""
    return (
        f"No interface in the output matches that name. The output has "
        f"{interfaces_in_output} interfaces; check the name or omit 'interface'."
    )


@dataclass(frozen=True)
class InterfaceRows:
    """The parsed rows of a ``show interfaces`` run, and whether the output was cut."""

    rows: list[dict[str, Any]]
    partial: bool


async def load_interface_rows(ctx: ToolContext, handle: str) -> InterfaceRows | ToolOutput:
    """The interface rows behind ``handle``, or the answer saying why they cannot be used."""
    loaded = await load_stored_result(ctx, handle)
    if isinstance(loaded, ToolOutput):
        return loaded
    if loaded.kind != PARSED_KIND or loaded.rows is None:
        return ToolOutput(NOT_PARSED_ROWS, is_error=True)
    if not any(is_interface_row(r) for r in loaded.rows):
        return ToolOutput(NO_INTERFACE_ROWS, is_error=True)
    return InterfaceRows(loaded.rows, loaded.partial)


def columns_error(
    rows: Sequence[dict[str, Any]], *, known: str, kind: str, topic: str, template: str
) -> ToolOutput:
    """The refusal when none of the columns a tool reads is in the rows.

    It lists the columns there are. ``known`` names the columns the tool knows, ``kind`` what they
    are, ``topic`` what nothing can be said about and ``template`` how the platform's template is
    called in the sentence.
    """
    columns = sorted({str(k) for r in rows if is_interface_row(r) for k in r})
    return ToolOutput(
        f"None of the {kind} this tool knows ({known}) is in the parsed rows, so nothing can be "
        f"said about {topic}. The {template} has the columns: "
        f"{', '.join(columns[:MAX_COLUMNS_SHOWN])}.",
        is_error=True,
    )

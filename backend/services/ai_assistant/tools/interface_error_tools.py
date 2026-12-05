"""``summarize_interface_errors``: which interfaces have error or drop counters (§54).

A pure read of the parsed rows of ``show interfaces`` (the ``parsed_output`` handle a TextFSM run
leaves). The server does the counting, so a device with hundreds of interfaces costs the model the
same as one with a few: it sees at most one preview of the interfaces that have a problem, never
the rows. It reads the handle as the calling user and checks the content opt-in on every call.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from services.ai_assistant.data_sharing import DataClass
from services.ai_assistant.interface_errors import (
    ALL_COUNTERS,
    ErrorSummary,
    summarize_interface_errors,
)
from services.ai_assistant.results.access import HANDLE_FIELD
from services.ai_assistant.results.permissions import DEVICE_OUTPUT
from services.ai_assistant.tools.base import Tool, ToolContext, ToolOutput
from services.ai_assistant.tools.parsed_interface_rows import (
    ambiguous_name,
    columns_error,
    load_interface_rows,
    no_matching_interface,
)
from services.ai_assistant.tools.result_publish import publish_table

# The kind of the table of interfaces with a problem that goes behind a handle.
FINDINGS_KIND = "interface_errors"

_CUMULATIVE = (
    "The counters are cumulative since the interface counters were last cleared (or the device "
    "booted): a non-zero value does not mean the problem is still happening. Say so, and use "
    "rates_percent to judge how much traffic is affected."
)
_PARTIAL_NOTE = (
    "The stored output was cut for size, so interfaces at the end of it may be missing and this "
    "answer may be incomplete. Say so in the answer and do not call the device clean."
)
_UNPARSED_NOTE = (
    "Another command in the same output did not parse, so the output is not fully checked. Say so "
    "and do not call the device clean."
)
_NO_DROPS_NOTE = (
    "The template of this platform has no drop counters, so drops were NOT checked: do not say "
    "there are no drops."
)
_NO_ERRORS_NOTE = (
    "The template of this platform has no error counters, so errors were NOT checked: do not say "
    "there are no errors."
)


class SummarizeInterfaceErrorsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    handle: str = HANDLE_FIELD
    interface: str | None = Field(
        default=None,
        max_length=100,
        description=(
            "Only this interface (full name or abbreviation such as 'Gi0/1'); omit it to check "
            "every interface of the device. It is reported even when it has no errors."
        ),
    )


def _summary_dict(summary: ErrorSummary, *, filtered: bool, complete: bool) -> dict[str, Any]:
    return {
        "interfaces_in_output": summary.interfaces_in_output,
        "interfaces_checked": summary.interfaces_checked,
        "interfaces_with_problems": summary.interfaces_with_problems,
        "interfaces_with_errors": summary.interfaces_with_errors,
        "interfaces_with_drops": summary.interfaces_with_drops,
        # Clean only when nothing is wrong AND everything was seen: a cut output, or a command of
        # it that did not parse, can hide the interface that has the errors.
        "complete": complete,
        "clean": summary.interfaces_with_problems == 0 and complete,
        "errors_checked": summary.errors_checked,
        "drops_checked": summary.drops_checked,
        "counter_totals": summary.counter_totals,
        "counters_looked_at": list(summary.counters_looked_at),
        "counters_not_in_output": list(summary.counters_not_in_output),
        "unparsed_commands": summary.unparsed,
        "rows_are": "the checked interfaces" if filtered else "interfaces with a problem",
    }


def _refusal(
    summary: ErrorSummary, args: SummarizeInterfaceErrorsInput, rows: Any
) -> ToolOutput | None:
    """The answer when no summary can be given: an ambiguous name, no match or no known counters."""
    if summary.ambiguous:
        return ToolOutput(ambiguous_name(summary.ambiguous), is_error=True)
    if args.interface is not None and summary.interfaces_checked == 0:
        return ToolOutput(no_matching_interface(summary.interfaces_in_output), is_error=True)
    if not summary.counters_looked_at:
        return columns_error(
            rows,
            known=", ".join(ALL_COUNTERS),
            kind="error or drop counters",
            topic="errors",
            template="template of this platform",
        )
    return None


def _notes(summary: ErrorSummary, *, partial: bool) -> str:
    notes = [_CUMULATIVE]
    if partial:
        notes.append(_PARTIAL_NOTE)
    if summary.unparsed:
        notes.append(_UNPARSED_NOTE)
    if not summary.drops_checked:
        notes.append(_NO_DROPS_NOTE)
    if not summary.errors_checked:
        notes.append(_NO_ERRORS_NOTE)
    return " ".join(notes)


async def _summarize_interface_errors(
    ctx: ToolContext, args: SummarizeInterfaceErrorsInput
) -> ToolOutput:
    loaded = await load_interface_rows(ctx, args.handle)
    if isinstance(loaded, ToolOutput):
        return loaded
    summary = summarize_interface_errors(loaded.rows, interface=args.interface)
    refusal = _refusal(summary, args, loaded.rows)
    if refusal is not None:
        return refusal
    complete = not loaded.partial and summary.unparsed == 0
    return await publish_table(
        ctx,
        [dict(f) for f in summary.findings],
        kind=FINDINGS_KIND,
        data_class=DataClass.CONTENT,
        permissions=DEVICE_OUTPUT,
        source_truncated=loaded.partial,
        note=_notes(summary, partial=loaded.partial),
        extra={
            "summary": _summary_dict(
                summary, filtered=args.interface is not None, complete=complete
            )
        },
    )


_DESCRIPTION = (
    "Which interfaces of a device have errors or drops, from the parsed rows of 'show interfaces' "
    "(the parsed handle of a confirmed propose_device_command run with parser 'textfsm'). Use it "
    'for "do you see interface errors on X"; do NOT page through the parsed rows yourself, this '
    "tool counts them on the server and returns only the interfaces that have a non-zero counter "
    "(input_errors, output_errors, crc, frame, overrun, abort, runts, giants, queue_drops, "
    "queue_output_drops and the NX-OS stomped_crc, short_frame, discards), worst first, with the "
    "packet counts and the error rate. 'summary' says how many interfaces were checked, how many "
    "have a problem and whether the device is clean: 'clean' is true only when 'complete' is too "
    "(the output was not cut and every command parsed). Nothing is run on the device. Needs the "
    "content switch."
)


def build_interface_error_tools() -> list[Tool]:
    return [
        Tool(
            "summarize_interface_errors",
            _DESCRIPTION,
            SummarizeInterfaceErrorsInput,
            _summarize_interface_errors,
        )
    ]

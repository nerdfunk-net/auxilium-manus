"""Messages the two interface-summary tools share (AT6-02).

``summarize_interface_errors`` and ``summarize_interface_utilization`` read the same parsed rows of
``show interfaces`` and refuse them with the same sentences; the wording is pinned by their tests.
"""

from __future__ import annotations

from collections.abc import Sequence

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

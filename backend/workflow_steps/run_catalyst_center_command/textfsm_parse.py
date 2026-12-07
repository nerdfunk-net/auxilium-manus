"""TextFSM parsing of raw CLI output into the shared ``{parsed, error}`` shape.

``run-command`` lets ``NetmikoService`` parse; steps that get their text some other way (for
example the Catalyst Center command runner) call this instead. Both land the result at
``parsed.<parsed_output_key>.<command>`` so a downstream step never needs to know which
path produced it. The user's custom templates come first, then ntc-templates. Parsing is
non-fatal per command.
"""

from __future__ import annotations

from typing import Any

from services.parsing.textfsm_templates import CustomTemplates, parse_cli_outputs, parse_ntc

# Catalyst Center ``network_driver`` values are Netmiko device types, which is what the
# ntc-templates index keys on (``cisco_xe`` falls back to ``cisco_ios`` inside Netmiko).


async def parse_with_textfsm(
    output: str,
    *,
    command: str,
    platform: str | None,
    templates: CustomTemplates | None = None,
) -> dict[str, Any]:
    """Return ``{"parsed": rows, "error": None}`` or ``{"parsed": None, "error": reason}``."""
    if not platform:
        return {
            "parsed": None,
            "error": "TextFSM needs a network driver; the device has none "
            "(set network_driver_override)",
        }
    if templates is None:
        entry = parse_ntc(platform, command, output)
    else:
        [entry] = await parse_cli_outputs(templates, platform, [(command, output)])
    return {"parsed": entry.rows, "error": entry.error}

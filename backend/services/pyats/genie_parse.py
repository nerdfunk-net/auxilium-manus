"""The shim's parse payload and response walk (WP-8, H7; AT11-03).

Ask the Net (``DbGenieParser``) and the Run Command step both send one device's commands to the
pyATS shim's ``parse_batch`` and read the per-command answers from its reply. The shape is here, so
a change to the shim's contract is made once. The error policy stays with each caller: the
assistant replaces the shim's text with fixed sentences; the step keeps a cleaned, capped text.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from services.parsing.text import clean_device_text

#: A shim error kept in a stored run is cut here (the assistant never keeps it at all).
MAX_SHIM_ERROR_CHARS = 300


def device_payload(os_name: str, outputs: Iterable[tuple[str, str]]) -> dict[str, Any]:
    """One device's entry of ``parse_batch(devices=...)``: its os and the outputs to parse."""
    return {
        "os": os_name,
        "commands": [{"command": command, "output": output} for command, output in outputs],
    }


def command_answers(response: Any, device_key: str) -> dict[str, Any] | None:
    """The per-command answers of ``device_key`` in a ``parse_batch`` reply.

    ``None`` when the reply is misshapen (no ``results``, no such device, no ``commands`` mapping):
    each caller decides whether that is an error.
    """
    try:
        commands = response["results"][device_key]["commands"]
    except KeyError, TypeError:
        return None
    return commands if isinstance(commands, dict) else None


def cap_shim_text(error: Any) -> str | None:
    """A shim error as plain, single-line, capped text; ``None`` when there is none."""
    if not error:
        return None
    return clean_device_text(error, MAX_SHIM_ERROR_CHARS)

"""The shim's parse payload and response walk, shared by Ask the Net and ``run-command`` (H7).

``DbGenieParser`` (the assistant) and the Run Command step both send ``{device: {"os", "commands":
[{"command", "output"}]}}`` to ``parse_batch`` and read
``response["results"][device]["commands"][command]``. The shape lives in one module; each caller
keeps its own error policy.
"""

from __future__ import annotations

import pytest

from services.pyats.genie_parse import (
    MAX_SHIM_ERROR_CHARS,
    cap_shim_text,
    command_answers,
    device_payload,
)


def test_the_payload_is_the_os_and_one_entry_per_command() -> None:
    assert device_payload("ios", [("show version", "Cisco"), ("show clock", "12:00")]) == {
        "os": "ios",
        "commands": [
            {"command": "show version", "output": "Cisco"},
            {"command": "show clock", "output": "12:00"},
        ],
    }


def test_the_answers_of_one_device_are_read_from_the_response() -> None:
    answers = {"show version": {"parsed": {"a": 1}, "error": None}}
    response = {"results": {"d1": {"commands": answers}, "d2": {"commands": {}}}}

    assert command_answers(response, "d1") == answers
    assert command_answers(response, "d2") == {}


@pytest.mark.parametrize(
    "response",
    [
        None,
        [],
        {},
        {"results": None},
        {"results": {}},
        {"results": {"d1": None}},
        {"results": {"d1": {}}},
        {"results": {"d1": {"commands": ["show version"]}}},
        {"results": {"d1": {"commands": None}}},
    ],
)
def test_a_misshapen_response_gives_none(response) -> None:
    assert command_answers(response, "d1") is None


def test_the_text_of_a_shim_error_is_plain_and_capped() -> None:
    assert cap_shim_text(None) is None
    assert cap_shim_text("") is None
    assert cap_shim_text("ParserNotFound") == "ParserNotFound"
    cleaned = cap_shim_text("a\x1b[31m\u202eb\n  c")
    assert cleaned == "a [31m b c"
    long = cap_shim_text("x" * (MAX_SHIM_ERROR_CHARS + 50))
    assert long == "x" * MAX_SHIM_ERROR_CHARS + "…"

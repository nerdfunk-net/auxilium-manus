"""The shared tool output helpers (H1): cap, encode, gate, no access."""

from __future__ import annotations

import json

from _ai_helpers import SHARE_ALL, SHARE_BASIC, SHARE_NOTHING, tool_context

from services.ai_assistant.data_sharing import DataClass, not_shared_marker
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.tools.output import cap_strings, gate, json_output, no_access

SECRET = "hunter2hunter2"


def test_cap_strings_cuts_every_string_leaf_with_the_marker() -> None:
    value = {"a": "x" * 501, "b": ["y" * 500, {"c": "z" * 600}], "n": 7, "t": ("w" * 600,)}

    capped = cap_strings(value)

    assert capped["a"] == "x" * 500 + "…"
    assert capped["b"][0] == "y" * 500  # exactly at the limit: kept
    assert capped["b"][1]["c"] == "z" * 500 + "…"
    assert capped["n"] == 7
    assert capped["t"] == ("w" * 600,)  # only dicts and lists are walked, as in every old copy


def test_cap_strings_takes_a_limit_and_a_marker() -> None:
    assert cap_strings(["e" * 30], limit=20, marker=" [cut]") == ["e" * 20 + " [cut]"]


def test_json_output_redacts_before_it_caps_and_encodes() -> None:
    redactor = Redactor()
    redactor.add_known_secrets((SECRET,))
    ctx = tool_context(redactor=redactor)

    out = json_output(ctx, {"line": f"password {SECRET}\nnext", "long": "l" * 600}, truncated=True)

    data = json.loads(out.content)
    assert SECRET not in out.content and data["line"].endswith("\nnext")
    assert data["long"] == "l" * 500 + "…"
    assert out.truncated and not out.is_error
    assert out.content == json.dumps(data, indent=1)


def test_gate_answers_the_first_class_not_shared_in_the_order_given() -> None:
    assert gate(tool_context(sharing=SHARE_ALL), DataClass.INVENTORY, DataClass.ADDRESSES) is None

    refused = gate(tool_context(sharing=SHARE_BASIC), DataClass.INVENTORY, DataClass.ADDRESSES)
    assert refused is not None and not refused.is_error
    assert json.loads(refused.content) == not_shared_marker(DataClass.ADDRESSES)

    first = gate(tool_context(sharing=SHARE_NOTHING), DataClass.ADDRESSES, DataClass.INVENTORY)
    assert first is not None
    assert json.loads(first.content)["not_shared"] == DataClass.ADDRESSES.value


def test_gate_keeps_the_family_encoding() -> None:
    ctx = tool_context(sharing=SHARE_NOTHING)
    marker = not_shared_marker(DataClass.INVENTORY)

    compact = gate(ctx, DataClass.INVENTORY)
    indented = gate(ctx, DataClass.INVENTORY, indent=1)

    assert compact is not None and compact.content == json.dumps(marker)
    assert indented is not None and indented.content == json.dumps(marker, indent=1)


def test_no_access_is_an_error_in_the_given_words() -> None:
    out = no_access("You cannot read this here.")
    assert out.is_error and out.content == "You cannot read this here."

"""One cleaner for text a device sent (WP-8, H6, AT7-06 / AT11-04).

Every consumer (the neighbour and BGP records of Ask the Net, the neighbour parser, the
``discover-network`` step) removes the same character class: control, C1, zero-width, line and
paragraph separators and bidirectional overrides. The policy around it (length, replacement,
ellipsis) stays with the caller.
"""

from __future__ import annotations

import pytest

from services.ai_assistant.learn import bgp_records
from services.ai_assistant.neighbors import records
from services.parsing.text import INVISIBLE, clean_device_text
from workflow_steps.discover_network.parsing import sanitize_text

# One of each class, written as escapes (a literal bidi override in source is what PLE2502 refuses).
CLASSES = {
    "control": "\x00",
    "escape": "\x1b",
    "delete": "\x7f",
    "c1": "\x85",
    "zero_width_space": "\u200b",
    "left_to_right_mark": "\u200e",
    "right_to_left_mark": "\u200f",
    "line_separator": "\u2028",
    "right_to_left_override": "\u202e",
    "byte_order_mark": "\ufeff",
}


@pytest.mark.parametrize("name", sorted(CLASSES))
def test_the_class_covers_every_kind(name: str) -> None:
    assert INVISIBLE.search(f"a{CLASSES[name]}b")


def test_ordinary_text_is_not_touched() -> None:
    assert INVISIBLE.search("core-sw1.example.com Gi1/0/1 über") is None


def test_clean_device_text_defaults() -> None:
    assert clean_device_text("a\u202eb \x1b[31m  c") == "a b [31m c"
    assert clean_device_text(None) == ""
    assert clean_device_text("x" * 150) == "x" * 100 + "…"


def test_clean_device_text_without_collapse_or_mark() -> None:
    text = clean_device_text(" a\u200b  b ", 3, collapse=False, mark_cut=False)
    # as bgp_records._text always did: strip, then cut (the cut may leave a space)
    assert text == "a  "
    assert clean_device_text("abcdef", 3, collapse=False, mark_cut=False) == "abc"


@pytest.mark.parametrize("name", sorted(CLASSES))
def test_every_consumer_removes_the_whole_class(name: str) -> None:
    char = CLASSES[name]
    assert char not in records.clean_text(f"a{char}b")
    assert char not in (bgp_records._text(f"a{char}b") or "")
    assert char not in sanitize_text(f"a{char}b")

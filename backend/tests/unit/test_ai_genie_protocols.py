"""``GenieParser`` parses, ``GenieLearner`` learns and compares (AT6-06, WP-12)."""

from __future__ import annotations

from typing import get_protocol_members

from services.ai_assistant.genie_parser import DbGenieParser
from services.ai_assistant.output_parser import GenieLearner, GenieParser, GenieSession


def test_the_two_halves_are_separate() -> None:
    assert get_protocol_members(GenieParser) == frozenset({"parse"})
    assert get_protocol_members(GenieLearner) == frozenset({"learn_replay", "diff_models"})


def test_the_session_is_both_halves_and_the_db_parser_implements_it() -> None:
    members = get_protocol_members(GenieSession)
    assert members == get_protocol_members(GenieParser) | get_protocol_members(GenieLearner)
    assert all(callable(getattr(DbGenieParser, name, None)) for name in members)

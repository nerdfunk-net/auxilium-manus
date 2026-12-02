"""The proposal kinds the backend may send and the ones the panel can read agree (G12, AT1-06)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from services.ai_assistant.proposal_kinds import (
    DISPLAY_KINDS,
    EDITOR_KINDS,
    PROPOSAL_KINDS,
    TOKEN_KINDS,
)
from services.ai_assistant.tools.base import ToolOutput
from services.ai_assistant.tools.config_backup_tools import CONFIG_DOWNLOAD_KIND
from services.ai_assistant.tools.file_compare_tools import COMPARE_KIND

PARSERS_TS = (
    Path(__file__).resolve().parents[3]
    / "frontend"
    / "src"
    / "components"
    / "features"
    / "ai-assistant"
    / "utils"
    / "proposal-parsers.ts"
)


def _ts_parser_kinds() -> set[str]:
    """The keys of the ``PARSERS`` table; the compiler ties them to the proposal union."""
    text = PARSERS_TS.read_text(encoding="utf-8")
    block = re.search(r"const PARSERS:[^{]*\{(.*?)\n\};", text, re.S)
    assert block, "PARSERS table not found in proposal-parsers.ts"
    return set(re.findall(r"^\s+(\w+):\s*\w+,?$", block.group(1), re.M))


def test_the_frontend_reads_exactly_the_kinds_the_backend_may_send() -> None:
    assert _ts_parser_kinds() == set(PROPOSAL_KINDS)


def test_every_kind_belongs_to_exactly_one_family() -> None:
    families = [TOKEN_KINDS, EDITOR_KINDS, DISPLAY_KINDS]
    assert set().union(*families) == set(PROPOSAL_KINDS)
    assert sum(len(f) for f in families) == len(PROPOSAL_KINDS)


def test_the_kinds_the_tools_name_are_known() -> None:
    assert {CONFIG_DOWNLOAD_KIND, COMPARE_KIND} <= DISPLAY_KINDS


def test_a_tool_output_accepts_a_known_kind() -> None:
    assert ToolOutput("x", proposal={"kind": "template"}).proposal == {"kind": "template"}


@pytest.mark.parametrize("proposal", [{}, {"kind": "mystery"}, {"kind": 5}, {"summary": "s"}])
def test_a_tool_output_refuses_a_proposal_of_an_unknown_kind(proposal: dict) -> None:
    with pytest.raises(ValueError, match="proposal kind"):
        ToolOutput("x", proposal=proposal)


def test_a_tool_output_without_a_proposal_is_unchanged() -> None:
    assert ToolOutput("x").proposal is None

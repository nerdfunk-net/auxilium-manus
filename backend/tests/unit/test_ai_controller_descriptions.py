"""AT8-08 / D6-b: the Catalyst Center and ACI tool descriptions leave the shared sentences to
CATALYST_PROMPT / ACI_PROMPT (sent with those tools) and end with one switch clause each."""

from __future__ import annotations

import re

import pytest

from services.ai_assistant.prompts import ACI_PROMPT, CATALYST_PROMPT
from services.ai_assistant.tools.aci_flow_tools import build_aci_flow_tools
from services.ai_assistant.tools.aci_tools import build_aci_tools
from services.ai_assistant.tools.base import Tool
from services.ai_assistant.tools.catalyst_center_border_tools import (
    build_catalyst_center_border_tools,
)
from services.ai_assistant.tools.catalyst_center_fabric_tools import (
    build_catalyst_center_fabric_tools,
)
from services.ai_assistant.tools.catalyst_center_health_tools import (
    build_catalyst_center_health_tools,
)
from services.ai_assistant.tools.catalyst_center_tools import build_catalyst_center_tools
from services.ai_assistant.tools.catalyst_center_vn_tools import build_catalyst_center_vn_tools

CATALYST = (
    *build_catalyst_center_tools(),
    *build_catalyst_center_health_tools(),
    *build_catalyst_center_fabric_tools(),
    *build_catalyst_center_vn_tools(),
    *build_catalyst_center_border_tools(),
)
ACI = build_aci_tools()  # includes the lookup, policy and flow tools
# Sentences each prompt block says once for every tool of its family.
_SAID_IN_THE_PROMPT = re.compile(
    r"source is configured|current view|view, not a live|collected view|configured view"
    r"|invent a threshold|report them as given|checked before any request"
)
_SWITCH = re.compile(r"\b(?:inventory|addresses|content)(?: data)? switch(?:es)?\b")


def _ids(tools: tuple[Tool, ...]) -> list[str]:
    return [tool.name for tool in tools]


@pytest.mark.parametrize("tool", CATALYST + ACI, ids=_ids(CATALYST + ACI))
def test_a_controller_description_leaves_the_shared_sentences_to_the_prompt(tool: Tool) -> None:
    assert not _SAID_IN_THE_PROMPT.search(tool.description), tool.name


@pytest.mark.parametrize("tool", CATALYST + ACI, ids=_ids(CATALYST + ACI))
def test_a_controller_description_ends_with_its_one_switch_clause(tool: Tool) -> None:
    clause = tool.description[tool.description.rindex(" Needs the ") :]
    assert clause.endswith("."), tool.name
    assert tool.description.count("Needs the ") == 1, tool.name
    assert _SWITCH.findall(tool.description) == _SWITCH.findall(clause), tool.name


def test_the_prompt_blocks_carry_what_the_descriptions_dropped() -> None:
    assert "no Catalyst Center source is configured" in CATALYST_PROMPT
    assert "configured view" in CATALYST_PROMPT and "not a live" in CATALYST_PROMPT
    assert "never your own thresholds" in CATALYST_PROMPT
    assert "no ACI source is configured" in ACI_PROMPT
    assert "APIC's current view" in ACI_PROMPT
    assert "programmed_summary" in ACI_PROMPT and "programmed_limits" in ACI_PROMPT


def test_check_aci_connectivity_leaves_the_leaf_reading_rules_to_the_prompt() -> None:
    (tool,) = build_aci_flow_tools()

    assert len(tool.description) < 900
    assert "programmed_summary" not in tool.description
    assert "verify_on_leaf" in tool.description  # still says the option exists


def test_get_aci_device_details_lists_its_facts_once() -> None:
    tool = next(t for t in build_aci_tools() if t.name == "get_aci_device_details")
    facts = tool.spec.input_schema["properties"]["facts"]

    assert "contracts" in facts["items"]["enum"]
    assert "contracts" not in facts["description"]

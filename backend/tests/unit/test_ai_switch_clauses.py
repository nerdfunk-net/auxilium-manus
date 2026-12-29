"""One switch clause per description, on every assistant surface (WP-15 follow-up, AT9b-08 item 2).

A tool whose answer depends on the user's data switches says so in **one closing sentence** that
starts "Needs ..." and names every switch the answer needs ("Needs no switch; ..." when part of the
answer is always shown). No other sentence names a data switch, and no description says "opt-in":
the user's setting is the switch, the same word the prompt blocks use.

A tool that needs no switch is on ``EXEMPT`` with the reason, reviewed against its handler. Each
clause was written from the tool's real gate (the ``ctx.sharing`` checks, ``gated`` fields, the
classes its stored result is read under), not from the old description.
"""

from __future__ import annotations

import re

import pytest

from services.ai_assistant.tools.base import Tool
from services.ai_assistant.tools.glossary_tools import STEP_ALIAS_TOOLS
from tests.unit.test_ai_tool_naming import _EVERY_TOOL, _every_tool_object

# A data switch as the descriptions and prompts name it; the bare word "switch" (a network switch,
# "switchport", an operator switch) does not count.
_SWITCH = re.compile(
    r"\b(?:inventory|addresses|content|custom fields|config context|report)(?: data)? "
    r"switch(?:es)?\b"
)
_OPT_IN = re.compile(r"\bopt-ins?\b")
_SENTENCE_END = re.compile(r"(?<=[.!?]) (?=[A-Z])")

_RESULT_RULE = "the switch rule of a stored handle is said once in RESULT_HANDLES_PROMPT"
_VOCABULARY = "a Nautobot name list: vocabulary names need no switch (§31)"
_CATALOGUE = "the report catalogue or saved definitions: names and types, no values"
_EDITOR = "an editor tool: reads definitions or reference text, no data class"
_RELEASED = "a released workflow's definition; the run's result is gated in get_run_result"

EXEMPT: dict[str, str] = {
    # Ask the Net
    "list_playbooks": "guidance, not data from the network",
    "get_playbook": "guidance, not data from the network",
    "render_playbook_flowchart": "draws reviewed guidance, not data from the network",
    "query_result": _RESULT_RULE,
    "fetch_slice": _RESULT_RULE,
    "diff_results": _RESULT_RULE,
    "list_location_types": _VOCABULARY,
    "list_roles": _VOCABULARY,
    "list_statuses": _VOCABULARY,
    "list_tags": _VOCABULARY,
    "list_device_types": _VOCABULARY,
    "list_platforms": _VOCABULARY,
    "list_namespaces": _VOCABULARY,
    "list_file_repositories": "§61: repository names; no data switch applies",
    "compare_file_with_nautobot": "§61: the model gets counts only, the card the values",
    "list_runs": "run metadata only (ids, status, timings)",
    "get_run_workflow": "needs workflows:read; the definition is redacted, no data class",
    "list_released_workflows": _RELEASED,
    "list_workflow_schedules": "§65: names, timing and state; no run inputs",
    "list_report_schedules": "§65: names, timing and state; no recipients",
    "describe_workflow": _RELEASED,
    "propose_workflow_run": _RELEASED,
    "list_report_sources": _CATALOGUE,
    "list_query_datasets": _CATALOGUE,
    "list_report_datasets": _CATALOGUE,
    "list_report_templates": _CATALOGUE,
    "propose_report": "checks the queries against the catalogue, reads no rows",
    # Reports page
    "list_datasets": _CATALOGUE,
    "describe_dataset": _CATALOGUE,
    "list_reports": _CATALOGUE,
    "propose_section_text": "proposes text for a saved report, reads no rows",
    # Inventory page
    "get_inventory_reference": _EDITOR,
    # Template editor
    "get_template_reference": _EDITOR,
    "list_templates": _EDITOR,
    "get_template": _EDITOR,
    "render_template": "renders with the user's custom variables; device and run data withheld",
    "propose_template": _EDITOR,
    # Workflow editor
    "get_workflow_reference": _EDITOR,
    "get_workflow_recipes": _EDITOR,
    "list_steps": _EDITOR,
    "get_step_schema": _EDITOR,
    "list_references": _EDITOR,
    "validate_workflow": _EDITOR,
    "propose_workflow": _EDITOR,
    "get_wiki_template": _EDITOR,
    "propose_workflow_notes": _EDITOR,
}
# Two tools share a name: the inventory page's ``get_glossary`` is gated on the inventory switch,
# the workflow editor's (step aliases) needs none.
_EXEMPT_OBJECTS = frozenset(id(tool) for tool in STEP_ALIAS_TOOLS)

_TOOLS = _every_tool_object()


def _id(tool: Tool) -> str:
    return f"{tool.name}#{id(tool) in _EXEMPT_OBJECTS}"


def _exempt(tool: Tool) -> bool:
    return tool.name in EXEMPT or id(tool) in _EXEMPT_OBJECTS


def _last_sentence(description: str) -> str:
    return _SENTENCE_END.split(description.strip())[-1]


@pytest.mark.parametrize("tool", _TOOLS, ids=[_id(t) for t in _TOOLS])
def test_a_description_names_its_switches_in_one_closing_clause(tool: Tool) -> None:
    description = tool.description
    assert not _OPT_IN.search(description), tool.name
    if _exempt(tool):
        assert _SWITCH.findall(description) == [], tool.name
        return
    clause = _last_sentence(description)
    assert clause.startswith("Needs "), (tool.name, clause)
    assert _SWITCH.search(clause) or clause.startswith("Needs no switch"), (tool.name, clause)
    assert _SWITCH.findall(description) == _SWITCH.findall(clause), tool.name


def test_every_exempt_tool_exists() -> None:
    assert sorted(set(EXEMPT) - _EVERY_TOOL) == []
    assert all(reason for reason in EXEMPT.values())


def test_the_pattern_counts_data_switches_only() -> None:
    text = (
        "Needs the inventory switch; addresses also need the addresses switch, descriptions the "
        "content data switch, custom fields the custom fields switch, rows the report data "
        "switch. A switchport on the access switch; the operator switch."
    )
    assert _SWITCH.findall(text) == [
        "inventory switch",
        "addresses switch",
        "content data switch",
        "custom fields switch",
        "report data switch",
    ]

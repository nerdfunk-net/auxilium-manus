"""Guard G7 (AT1-03, D7-a): one naming rule over the tools of every assistant surface.

A name is ``<verb>_<object>``; the verb tells the model, and a reviewer, a read from an effect.
Reads use the read verbs, every proposal starts with ``propose_`` and the one card that is not a
proposal starts with ``offer_``. No name starts with a verb that sounds like an effect the tool
does not have (``run_``, ``trigger_``, ``execute_``, ``start_``, ``delete_``). The same list is
in ``doc/ai_integration/AI_ASSISTANT.md`` §3.5.
"""

from __future__ import annotations

import itertools
import json
import re
import typing
from typing import Any

from models.ai_assistant import AssistantContext
from services.ai_assistant.general_capabilities import known_general_tool_names
from services.ai_assistant.tools.base import Tool
from services.ai_assistant.tools.glossary_tools import GLOSSARY_TOOLS, STEP_ALIAS_TOOLS
from services.ai_assistant.tools.inventory_filter_tools import INVENTORY_FILTER_TOOLS
from services.ai_assistant.tools.inventory_tools import INVENTORY_TOOLS
from services.ai_assistant.tools.report_tools import REPORT_TOOLS
from services.ai_assistant.tools.run_tools import RUN_VIEWER_TOOLS
from services.ai_assistant.tools.template_tools import TEMPLATE_EDITOR_TOOLS
from services.ai_assistant.tools.workflow_notes_tools import (
    GET_NOTES_TOOL,
    GET_TEMPLATE_TOOL,
    PROPOSE_NOTES_TOOL,
)
from services.ai_assistant.tools.workflow_tools import WORKFLOW_EDITOR_TOOLS

READ_VERBS = frozenset(
    {
        "get",  # one thing
        "list",  # several, paged
        "find",  # look up by a value the user gave
        "search",  # text / pattern match
        "summarize",  # server-side condensing
        "compare",  # two inputs
        "diff",
        "differential",
        "check",  # a verdict
        "analyze",
        "describe",  # a definition
        "preview",  # try without proposing
        "query",  # read a stored handle
        "fetch",
        "resolve",  # resolve a saved inventory
        "parse",  # turn stored output into rows
        "render",  # render a template without saving
        "validate",  # check a template or filter
    }
)
EFFECT_VERBS = frozenset({"propose", "offer"})
FORBIDDEN_VERBS = frozenset({"run", "trigger", "execute", "start", "delete"})

SURFACE_TOOLS: dict[str, frozenset[str]] = {
    "template_editor": frozenset(t.name for t in TEMPLATE_EDITOR_TOOLS),
    "workflow_editor": frozenset(
        t.name
        for t in (
            *WORKFLOW_EDITOR_TOOLS,
            *STEP_ALIAS_TOOLS,
            GET_NOTES_TOOL,
            GET_TEMPLATE_TOOL,
            PROPOSE_NOTES_TOOL,
        )
    ),
    "run_viewer": frozenset(t.name for t in RUN_VIEWER_TOOLS),
    "inventory": frozenset(
        t.name for t in (*INVENTORY_TOOLS, *INVENTORY_FILTER_TOOLS, *GLOSSARY_TOOLS)
    ),
    "reports": frozenset(t.name for t in REPORT_TOOLS),
    "general": known_general_tool_names(),
}


def _surfaces() -> set[str]:
    union = typing.get_args(AssistantContext)[0]
    return {
        typing.get_args(member.model_fields["surface"].annotation)[0]
        for member in typing.get_args(union)
    }


def test_every_surface_is_covered() -> None:
    assert set(SURFACE_TOOLS) == _surfaces()
    assert all(SURFACE_TOOLS.values())


def test_every_tool_name_follows_the_one_naming_rule() -> None:
    wrong = {
        (surface, name)
        for surface, names in SURFACE_TOOLS.items()
        for name in names
        if name.split("_", 1)[0] not in READ_VERBS | EFFECT_VERBS or "_" not in name
    }
    assert wrong == set()


def test_no_tool_name_starts_with_an_effect_it_does_not_have() -> None:
    every = frozenset().union(*SURFACE_TOOLS.values())
    assert not READ_VERBS & FORBIDDEN_VERBS and not EFFECT_VERBS & FORBIDDEN_VERBS
    assert {n for n in every if n.split("_", 1)[0] in FORBIDDEN_VERBS} == set()


def test_the_same_name_means_the_same_input_on_every_surface() -> None:
    """D7-a: ``preview_report_query`` is one tool to the model, wherever it is offered."""
    from services.ai_assistant.tools.report_general_tools import build_general_report_tools

    reports = {t.name: t.spec.input_schema for t in REPORT_TOOLS}
    general = {t.name: t.spec.input_schema for t in build_general_report_tools(can_propose=True)}

    shared = set(reports) & set(general)
    assert "preview_report_query" in shared
    for name in shared:
        assert reports[name] == general[name], name


# -- G6 (AT9b-06): every tool a prompt, a description or a playbook names exists -------------------

_TOOL_TOKEN = re.compile(r"(?<![\w-])([a-z][a-z0-9]*(?:_[a-z0-9]+)+)(?![\w=-])")
_EVERY_TOOL = frozenset().union(*SURFACE_TOOLS.values())
_VERBS = READ_VERBS | EFFECT_VERBS | FORBIDDEN_VERBS


def _every_tool_object() -> list[Tool]:
    from services.ai_assistant.data_sharing import SharingPolicy
    from services.ai_assistant.general_capabilities import (
        _ARGUMENT_OF,
        _BY_NAME,
        CAPABILITIES,
        Offer,
    )

    full = Offer(
        readers={name: True for name in _ARGUMENT_OF.values()},
        has_store=True,
        sharing=SharingPolicy(),
        offered=frozenset(_BY_NAME),
    )
    return [
        *(tool for entry in CAPABILITIES for tool in entry.tools(full)),
        *TEMPLATE_EDITOR_TOOLS,
        *WORKFLOW_EDITOR_TOOLS,
        *STEP_ALIAS_TOOLS,
        GET_NOTES_TOOL,
        GET_TEMPLATE_TOOL,
        PROPOSE_NOTES_TOOL,
        *RUN_VIEWER_TOOLS,
        *INVENTORY_TOOLS,
        *INVENTORY_FILTER_TOOLS,
        *GLOSSARY_TOOLS,
        *REPORT_TOOLS,
    ]


def _property_names(node: Any) -> set[str]:
    names: set[str] = set()
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "properties" and isinstance(value, dict):
                names |= set(value)
            names |= _property_names(value)
    elif isinstance(node, list):
        for item in node:
            names |= _property_names(item)
    return names


# A parameter whose name starts with a verb (run_id, compare_with_nautobot) is not a tool name.
_PARAMETERS = frozenset().union(
    *(_property_names(t.spec.input_schema) for t in _every_tool_object())
)


# Words that start with a verb and are neither a tool nor a parameter: template variables.
_NOT_TOOLS = frozenset({"run_input"})


def _named_tools(text: str) -> set[str]:
    return {
        t
        for t in _TOOL_TOKEN.findall(text)
        if t.split("_", 1)[0] in _VERBS and t not in _PARAMETERS | _NOT_TOOLS
    }


def _prompt_texts() -> dict[str, str]:
    from services.ai_assistant import prompts, surfaces

    texts = {
        f"{module.__name__}.{name}": value
        for module in (prompts, surfaces)
        for name, value in vars(module).items()
        if name.isupper() and isinstance(value, str)
    }
    for combo in itertools.product((False, True), repeat=3):
        texts[f"general_prompt{combo}"] = prompts.general_prompt(
            device_commands=combo[0], workflows=combo[1], reports=combo[2]
        )
    return texts


def test_every_tool_a_prompt_names_exists() -> None:
    unknown = {
        (where, name)
        for where, text in _prompt_texts().items()
        for name in _named_tools(text) - _EVERY_TOOL
    }
    assert unknown == set()


def test_every_tool_a_description_names_exists() -> None:
    unknown = {
        (tool.name, name)
        for tool in _every_tool_object()
        for name in _named_tools(tool.description + json.dumps(tool.spec.input_schema))
        - _EVERY_TOOL
    }
    assert unknown == set()


def test_every_tool_object_is_on_a_surface() -> None:
    assert {tool.name for tool in _every_tool_object()} == _EVERY_TOOL


def test_every_tool_a_built_in_playbook_names_exists() -> None:
    from services.ai_assistant import playbooks

    for path in sorted(playbooks.BUILTIN_PLAYBOOK_DIR.glob("*.md")):
        unknown = _named_tools(path.read_text(encoding="utf-8")) - _EVERY_TOOL
        assert unknown == set(), path.name

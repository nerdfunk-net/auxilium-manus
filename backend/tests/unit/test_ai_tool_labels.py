"""Every tool has an activity label the panel shows; the backend sends it (G11, AT10-05, D7-c)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from services.ai_assistant.general_capabilities import known_general_tool_names
from services.ai_assistant.tool_labels import FALLBACK_LABEL, TOOL_LABELS, tool_label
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

TOOLS_DIR = Path(__file__).resolve().parents[2] / "services" / "ai_assistant" / "tools"


def _every_tool_name() -> set[str]:
    """The general surface's tools, every editor surface's tools and the notes tools."""
    names = set(known_general_tool_names())
    for group in (
        TEMPLATE_EDITOR_TOOLS,
        RUN_VIEWER_TOOLS,
        WORKFLOW_EDITOR_TOOLS,
        INVENTORY_TOOLS,
        INVENTORY_FILTER_TOOLS,
        GLOSSARY_TOOLS,
        STEP_ALIAS_TOOLS,
        REPORT_TOOLS,
        (GET_NOTES_TOOL, GET_TEMPLATE_TOOL, PROPOSE_NOTES_TOOL),
    ):
        names |= {tool.name for tool in group}
    return names


def _literal_tool_names() -> set[str]:
    """Names written as ``Tool("name", ...)`` in the tool modules (a second way to find them)."""
    found: set[str] = set()
    for path in TOOLS_DIR.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "Tool"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                found.add(node.args[0].value)
    return found


def test_every_tool_has_a_label() -> None:
    assert sorted(_every_tool_name() - set(TOOL_LABELS)) == []


def test_every_tool_written_as_a_literal_has_a_label() -> None:
    assert sorted(_literal_tool_names() - set(TOOL_LABELS)) == []


def test_no_label_names_a_tool_that_does_not_exist() -> None:
    assert sorted(set(TOOL_LABELS) - _every_tool_name() - _literal_tool_names()) == []


@pytest.mark.parametrize("name", sorted(TOOL_LABELS))
def test_a_label_is_one_short_plain_line(name: str) -> None:
    label = TOOL_LABELS[name]

    assert label == label.strip() and 3 <= len(label) <= 80
    assert label.isprintable() and "\n" not in label


def test_an_unknown_name_gets_the_fixed_label_never_the_name() -> None:
    # The name comes from the model; it must not reach the panel as text of ours.
    assert tool_label("totally_made_up\nname") == FALLBACK_LABEL
    assert tool_label("list_devices") == TOOL_LABELS["list_devices"]

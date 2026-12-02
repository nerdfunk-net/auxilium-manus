"""The tools of every assistant surface as data, and the catalogue the reference document shows.

``every_tool`` and ``catalogue_sections`` read the code (the capability table of Ask the Net and
the tool lists of the editor surfaces), so the tables in ``doc/ai_toolchain/REFERENCE.md`` are
generated from it and cannot lag behind (``scripts/gen_ai_tool_catalogue.py``, guard G9 in
``tests/unit/test_ai_tool_catalogue.py``). Nothing here is called at request time.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from core.config import settings
from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.general_capabilities import (
    _ARGUMENT_OF,
    _BY_NAME,
    CAPABILITIES,
    Capability,
    Offer,
)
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

# The editor surfaces and the tools each can offer (some only for a user who may write).
EDITOR_SURFACES: dict[str, tuple[Tool, ...]] = {
    "template_editor": tuple(TEMPLATE_EDITOR_TOOLS),
    "workflow_editor": (
        *WORKFLOW_EDITOR_TOOLS,
        *STEP_ALIAS_TOOLS,
        GET_NOTES_TOOL,
        GET_TEMPLATE_TOOL,
        PROPOSE_NOTES_TOOL,
    ),
    "run_viewer": tuple(RUN_VIEWER_TOOLS),
    "inventory": (*INVENTORY_TOOLS, *INVENTORY_FILTER_TOOLS, *GLOSSARY_TOOLS),
    "reports": tuple(REPORT_TOOLS),
}


def _full_offer() -> Offer:
    return Offer(
        readers={name: True for name in _ARGUMENT_OF.values()},
        has_store=True,
        sharing=SharingPolicy(),
        offered=frozenset(_BY_NAME),
    )


def general_tools_by_capability() -> list[tuple[Capability, tuple[Tool, ...]]]:
    """The capabilities of Ask the Net that add tools, with the tools they add, in table order."""
    full = _full_offer()
    pairs = [(entry, tuple(entry.tools(full))) for entry in CAPABILITIES]
    return [(entry, tools) for entry, tools in pairs if tools]


def every_tool() -> list[Tool]:
    """Every tool object of every surface (a tool on two surfaces appears twice)."""
    general = [tool for _entry, tools in general_tools_by_capability() for tool in tools]
    editor = [tool for tools in EDITOR_SURFACES.values() for tool in tools]
    return [*general, *editor]


def every_tool_name() -> frozenset[str]:
    return frozenset(tool.name for tool in every_tool())


# -- the text of one row -----------------------------------------------------------------------

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")
_NEEDS = re.compile(r"(?:^|(?<=[.!?]\s))(Needs [^|]*)$")


def _squash(text: str) -> str:
    return " ".join(text.split())


def summary_of(description: str) -> str:
    """The first sentence of a tool description."""
    return _SENTENCE_END.split(_squash(description), maxsplit=1)[0]


def needs_of(description: str) -> str:
    """The closing "Needs ..." sentence (the switches the answer needs), or ``-``."""
    match = _NEEDS.search(_squash(description))
    return match.group(1) if match else "-"


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def grant_of(entry: Capability) -> str:
    """What grants a capability: permissions, operator switch, content switch, dependencies."""
    parts = [f"`{resource}:{action}`" for resource, action in entry.permissions]
    if entry.switch:
        parts.append(f"operator switch `{entry.switch.upper()}`")
        if not getattr(settings, entry.switch, True):
            parts[-1] += " (off by default)"
    if entry.needs_content:
        parts.append("content switch")
    if entry.needs_store:
        parts.append("result store")
    if entry.requires:
        parts.append("with " + ", ".join(f"`{name}`" for name in entry.requires))
    if entry.requires_any:
        parts.append("with one of " + ", ".join(f"`{name}`" for name in entry.requires_any))
    return " + ".join(parts) or "a reader the session has"


@dataclass(frozen=True)
class CatalogueSection:
    heading: str
    grant: str
    tools: tuple[Tool, ...]


def catalogue_sections() -> list[CatalogueSection]:
    sections = [
        CatalogueSection(f"Ask the Net: `{entry.name}`", grant_of(entry), tools)
        for entry, tools in general_tools_by_capability()
    ]
    sections.extend(
        CatalogueSection(f"Surface `{surface}`", "the assistant of that page", tools)
        for surface, tools in EDITOR_SURFACES.items()
    )
    return sections


def render_catalogue() -> str:
    """The catalogue as Markdown: one table per capability or surface."""
    names = every_tool_name()
    lines = [
        f"{len(names)} tools; a tool offered on two surfaces is listed under each.",
        "",
    ]
    for section in catalogue_sections():
        lines += [f"#### {section.heading}", "", f"Offered with: {section.grant}.", ""]
        lines += ["| Tool | What | Needs |", "|---|---|---|"]
        for tool in section.tools:
            lines.append(
                f"| `{tool.name}` | {_cell(summary_of(tool.description))} "
                f"| {_cell(needs_of(tool.description))} |"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"

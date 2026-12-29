"""Playbook tools for Ask the Net: ``list_playbooks``, ``get_playbook`` and
``render_playbook_flowchart``.

A playbook is a reviewed text recipe for a class of problems (doc/AI_TOOL_CHAIN.md §21). All tools
are pure reads of the merged built-in and local files (``playbooks.py``). The model passes a name,
never a path. Class B playbooks (operator-written text that names internal sites or roles) are
shown only to a user who shared inventory data, exactly like device names (§25.10 (2)).
"""

from __future__ import annotations

import difflib
import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from services.ai_assistant.data_sharing import DataClass, not_shared_marker
from services.ai_assistant.playbooks import Playbook, load_playbooks
from services.ai_assistant.tools.base import AVAILABLE_TOOLS_KEY, Tool, ToolContext, ToolOutput

# Entries per answer stay well under the tool output cap, so the JSON is never cut mid-string.
_LIST_BUDGET_CHARS = 14_000
_MAX_SUGGESTIONS = 3
_MAX_NAMES_LISTED = 10
# The card kind is generic, so a later tool can draw other diagrams with it (§68).
DIAGRAM_KIND = "diagram"
DIAGRAM_FORMAT = "mermaid"


class ListPlaybooksInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offset: int = Field(
        default=0, ge=0, le=100_000, description="Start here when a previous answer had next_offset"
    )


class GetPlaybookInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The same slug pattern as playbook names, so a bad name fails validation and is never
    # quoted back to the model.
    name: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[a-z][a-z0-9-]*$",
        description="Playbook name as list_playbooks returns it",
    )


def known_general_tool_names() -> frozenset[str]:
    """Every tool name the ``general`` surface can offer; playbooks are validated against it."""
    # Imported here: the capability table imports this module (its playbook entry).
    from services.ai_assistant.general_capabilities import known_general_tool_names as known

    return known()


def _visible(ctx: ToolContext, playbook: Playbook) -> bool:
    return playbook.data_class == "A" or ctx.sharing.allows(DataClass.INVENTORY)


def _unavailable(ctx: ToolContext, playbook: Playbook) -> list[str]:
    available = ctx.extras.get(AVAILABLE_TOOLS_KEY)
    if available is None:
        return []
    return [t for t in playbook.tools if t not in available]


def _load() -> list[Playbook]:
    return list(load_playbooks(known_tools=known_general_tool_names()).playbooks)


def playbook_tool_names() -> frozenset[str]:
    """Every tool some playbook names (the general session offers playbooks only with one)."""
    return frozenset(tool for playbook in _load() for tool in playbook.tools)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _entry(ctx: ToolContext, p: Playbook) -> dict[str, Any]:
    return {
        "name": p.name,
        "title": p.title,
        "when": p.when,
        "tools": list(p.tools),
        "tools_unavailable": _unavailable(ctx, p),
        "source": p.source,
        "overrides_builtin": p.overrides_builtin,
    }


def _page(entries: list[dict[str, Any]], offset: int) -> tuple[list[dict[str, Any]], int | None]:
    """Whole entries from ``offset`` that fit the budget (at least one), and the next offset."""
    page: list[dict[str, Any]] = []
    used = 0
    for index in range(offset, len(entries)):
        size = len(_json(entries[index])) + 2
        if page and used + size > _LIST_BUDGET_CHARS:
            return page, index
        page.append(entries[index])
        used += size
    return page, None


async def _list_playbooks(ctx: ToolContext, args: ListPlaybooksInput) -> ToolOutput:
    everything = _load()
    shown = [p for p in everything if _visible(ctx, p)]
    entries = [_entry(ctx, p) for p in shown]
    page, next_offset = _page(entries, args.offset)
    result: dict[str, Any] = {"playbooks": page, "total": len(entries)}
    if next_offset is not None:
        result["next_offset"] = next_offset
    if len(shown) < len(everything):
        result.update(not_shared_marker(DataClass.INVENTORY))
        result["withheld_playbooks"] = len(everything) - len(shown)
    if not result["playbooks"]:
        result["note"] = (
            "No playbook is available. Proceed without one and tell the user that none applied."
        )
    return ToolOutput(_json(result))


def _find(ctx: ToolContext, name: str) -> Playbook | ToolOutput:
    """The playbook of this name, or the error answer for a name the user cannot use."""
    playbooks = _load()
    found = next((p for p in playbooks if p.name == name), None)
    # A playbook the user may not see is answered exactly like one that does not exist: the exact
    # name must not confirm it. list_playbooks already says how many are withheld.
    if found is None or not _visible(ctx, found):
        names = [p.name for p in playbooks if _visible(ctx, p)]
        close = difflib.get_close_matches(name, names, n=_MAX_SUGGESTIONS, cutoff=0.6)
        hint = close or names[:_MAX_NAMES_LISTED]
        return ToolOutput(
            f"No playbook named '{name}'. "
            + (f"Available: {', '.join(hint)}." if hint else "No playbook is available."),
            is_error=True,
        )
    ctx.audit_refs.add(f"playbook:{found.name}")
    return found


async def _get_playbook(ctx: ToolContext, args: GetPlaybookInput) -> ToolOutput:
    found = _find(ctx, args.name)
    if isinstance(found, ToolOutput):
        return found
    missing = _unavailable(ctx, found)
    if not missing:
        return ToolOutput(found.body)
    return ToolOutput(
        f"{found.body}\n\nNote: these tools are not available to this user right now: "
        f"{', '.join(missing)}. Skip the steps that need them and say so in the answer."
    )


async def _render_playbook_flowchart(ctx: ToolContext, args: GetPlaybookInput) -> ToolOutput:
    found = _find(ctx, args.name)
    if isinstance(found, ToolOutput):
        return found
    if found.flowchart is None:
        return ToolOutput(
            f"No flowchart is available for the playbook '{found.name}'. Tell the user that; do "
            "not draw one yourself."
        )
    proposal = {
        "kind": DIAGRAM_KIND,
        "format": DIAGRAM_FORMAT,
        "title": found.title,
        "source": found.flowchart,
    }
    return ToolOutput(
        f"The flowchart of '{found.name}' is shown to the user in a card below your answer. Do not "
        "repeat or redraw it.",
        proposal=proposal,
    )


_LIST_DESCRIPTION = (
    "List the playbooks: reviewed step-by-step recipes for troubleshooting questions (for example "
    "'a destination is not reachable'). Each entry has name, title, when it applies, the tools it "
    "uses and which of those this user does not have. Call it first for a troubleshooting "
    "request, then get_playbook for the one that matches. Also call it when the user asks which "
    "playbooks exist or what questions you can answer with them."
)
_GET_DESCRIPTION = (
    "Read one playbook by name and follow its steps in order. It is guidance, not data from the "
    "network: it grants no extra rights and never allows changes."
)


_FLOWCHART_DESCRIPTION = (
    "Show the user the reviewed flowchart of one playbook as a drawing in a card. Use it when the "
    "user asks to see, show or draw the flowchart or diagram of a playbook. You do not receive the "
    "drawing; never write a diagram yourself."
)


def build_playbook_tools() -> list[Tool]:
    return [
        Tool("list_playbooks", _LIST_DESCRIPTION, ListPlaybooksInput, _list_playbooks),
        Tool("get_playbook", _GET_DESCRIPTION, GetPlaybookInput, _get_playbook),
        Tool(
            "render_playbook_flowchart",
            _FLOWCHART_DESCRIPTION,
            GetPlaybookInput,
            _render_playbook_flowchart,
        ),
    ]

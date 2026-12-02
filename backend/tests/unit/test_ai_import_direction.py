"""Import direction of the assistant package (WP-12, AT1-04, AT5-03).

A reader owns its contract (Protocol and errors); a tool imports from the reader, never the other
way round. So no module under ``services/ai_assistant`` outside ``tools/`` imports
``services.ai_assistant.tools.*``, lazy imports included. The composition roots below build the
tools and so must import them; the list is a ratchet: a new importer fails, and so does an entry
that no longer imports a tool module.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "services" / "ai_assistant"
TOOLS_PREFIX = "services.ai_assistant.tools"

# file (relative to services/ai_assistant) -> why it may import tool modules
COMPOSITION_ROOTS: dict[str, str] = {
    "surfaces.py": "builds the tool sets and their context keys",
    "general_capabilities.py": "the capability table names every tool builder",
    "tool_catalogue.py": "lists the tools of every surface for the generated reference",
    "chat_service.py": "types the toolbox it hands to the loop (tools.base.Toolbox)",
    "agent_loop.py": "runs a tools.base.Toolbox",
    "results/access.py": "answers a tool call: tools.base.ToolContext / ToolOutput, nothing else",
}


def _imports_tools(path: Path) -> list[int]:
    lines: list[int] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            hit = node.module == TOOLS_PREFIX or node.module.startswith(TOOLS_PREFIX + ".")
            # ``from services.ai_assistant import tools`` is a tool import too.
            if node.module == "services.ai_assistant" and any(
                alias.name == "tools" for alias in node.names
            ):
                hit = True
            if hit:
                lines.append(node.lineno)
        elif isinstance(node, ast.Import):
            lines.extend(
                node.lineno
                for alias in node.names
                if alias.name == TOOLS_PREFIX or alias.name.startswith(TOOLS_PREFIX + ".")
            )
    return lines


def _importers() -> dict[str, list[int]]:
    found: dict[str, list[int]] = {}
    for path in sorted(ROOT.rglob("*.py")):
        relative = path.relative_to(ROOT)
        if relative.parts[0] == "tools":
            continue
        lines = _imports_tools(path)
        if lines:
            found[relative.as_posix()] = lines
    return found


def test_only_the_composition_roots_import_tool_modules() -> None:
    unexpected = {f: ls for f, ls in _importers().items() if f not in COMPOSITION_ROOTS}
    assert unexpected == {}, (
        "a reader or service imports a tool module; move the contract into the reader "
        f"(or a *_contract module) and import it from there in the tool: {unexpected}"
    )


def test_every_composition_root_still_imports_a_tool_module() -> None:
    stale = sorted(set(COMPOSITION_ROOTS) - set(_importers()))
    assert stale == [], f"remove from COMPOSITION_ROOTS (no longer imports tools/): {stale}"

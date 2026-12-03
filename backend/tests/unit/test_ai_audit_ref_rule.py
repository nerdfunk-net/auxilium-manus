"""Guard G20 (AT1-08): every tool module records what it read, or says why it does not.

The rule is in ``doc/ai_toolchain/REFERENCE.md`` §3 ("Audit references"): a read of an external
system records the source id, a read of a stored object records its id, a proposal records the
object it proposes against. This guard is deliberately coarse: it works per module, not per
tool. A module that builds ``Tool(...)`` objects must reach one of the recording helpers (or add
to ``ctx.audit_refs`` itself) or be on ``EXEMPT`` with its reason; an entry that no longer needs
its exemption fails the second test, so the list cannot rot.
"""

from __future__ import annotations

import ast
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[2] / "services" / "ai_assistant" / "tools"

# Names whose use in a module means it records (directly, or through the helper that does).
RECORDERS = frozenset(
    {
        "audit_refs",  # ctx.audit_refs.add(...) / .update(...)
        "record_nautobot_source",  # nautobot:<source_id>
        "record_inventory_source",  # nautobot:<source_id> of the inventory page
        "sources_or_error",  # <controller>:<source_id> per source read
        "make_device_proposal",  # device:<id>
        "load_stored_result",  # result:<handle>, on every read of a handle
        "load_device_output",  # a device_output helper that calls load_stored_result
        "load_interface_rows",  # a parsed_interface_rows helper that calls load_stored_result
    }
)

# Modules that build tools and record nothing, each with the reason.
EXEMPT: dict[str, str] = {
    "client_data_tools.py": (
        "reads the app's own collected-client tables: rows are observations without an object id "
        "of their own, and the permission is checked on every call"
    ),
    "dns_tools.py": "a lookup has no source id; every lookup writes its own line (log_dns_lookup)",
    "workflow_tools.py": (
        "works on the unsaved canvas the user has open and reads no stored object; "
        "the notes tools, which read one, record workflow_notes:<id>"
    ),
}


def _defines_tools(tree: ast.AST) -> bool:
    return any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "Tool"
        for n in ast.walk(tree)
    )


def _names(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.alias):
            names.add(node.name)
    return names


def _tool_modules() -> dict[str, bool]:
    """Every module under ``tools/`` that builds tools, and whether it reaches a recorder."""
    found: dict[str, bool] = {}
    for path in sorted(TOOLS.glob("*.py")):
        tree = ast.parse(path.read_text())
        if _defines_tools(tree):
            found[path.name] = bool(_names(tree) & RECORDERS)
    return found


def test_every_tool_module_records_or_is_exempt_with_a_reason() -> None:
    missing = [m for m, records in _tool_modules().items() if not records and m not in EXEMPT]
    assert not missing, (
        f"these tool modules reach no audit-ref recorder (REFERENCE.md §3): {missing}; "
        "record the source or object id, or add the module to EXEMPT with its reason"
    )


def test_the_exempt_list_is_not_stale() -> None:
    modules = _tool_modules()
    stale = [m for m in EXEMPT if m not in modules or modules[m]]
    assert not stale, f"these modules record now or no longer build tools; remove them: {stale}"


def test_every_exemption_has_a_reason() -> None:
    assert all(len(reason) > 20 for reason in EXEMPT.values())

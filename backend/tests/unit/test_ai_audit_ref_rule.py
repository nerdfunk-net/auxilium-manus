"""Guard G20 (AT1-08): every tool records what it read, or says why it does not.

The rule is in ``doc/ai_toolchain/REFERENCE.md`` §3 ("Audit references"): a read of an external
system records the source id, a read of a stored object records its id, a proposal records the
object it proposes against. The guard works per tool: for every ``Tool(...)`` a module builds it
follows the handler through the functions of the same module (static, by name) and asks whether
the handler can reach one of the recording helpers (or add to ``ctx.audit_refs`` itself). A tool
that cannot is on ``EXEMPT`` with its reason; an entry that no longer needs its exemption fails
the stale test, so the list cannot rot. A handler the walk cannot resolve is a failure, not a
pass. The walk is by name, so it is generous where two functions of a module share a name and
where a recorder is named but not called: a module-level scan plus this guard's own tests keep
that visible, the behaviour of each recorder is pinned by its own tests.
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
        "call_reader",  # batfish_common: batfish:<source>/<network>
        "run_target_query",  # batfish_common: the same, for a model query
    }
)

# Tools that record nothing, keyed ``module.py:handler``, each with the reason. A reason that starts
# with "KNOWN GAP" names a tool that reads a stored object or an external system and still records
# no id: not a decision to leave it out, an open item (doc/OPEN_TODOS.md), listed so it cannot grow.
_OWN_TABLES = (
    "reads the app's own collected-client tables: rows are observations without an object id of "
    "their own, and the permission is checked on every call"
)
_LISTING = "a listing of what the user may see: no single object id to record"
_STATIC = "answers with fixed text or a fixed catalogue; no stored object or source is read"
_UNSAVED = (
    "works on the unsaved text the user has open and reads no stored object; the tools that read "
    "one record its id"
)
EXEMPT: dict[str, str] = {
    "client_data_tools.py:_find_client": _OWN_TABLES,
    "client_data_tools.py:_list_clients": _OWN_TABLES,
    "client_data_tools.py:_get_history": _OWN_TABLES,
    "client_data_tools.py:_coverage": _OWN_TABLES,
    "dns_tools.py:_get_dns_lookup": "a lookup has no source id; every lookup writes its own line",
    "config_backup_tools.py:_list_config_backups": (
        "lists the repositories that have a config path (configured names, no device or file read)"
    ),
    "config_backup_tools.py:_offer_config_download": (
        "KNOWN GAP: looks up one stored result handle for the card and records no result:<handle>"
    ),
    "file_compare_tools.py:_list_file_repositories": (
        "lists the csv repositories (configured names); no file is read"
    ),
    "glossary_tools.py:_get_step_alias": "reads the app's own global glossary table; no object id",
    "inventory_filter_tools.py:_get_inventory_reference": _STATIC,
    "inventory_tools.py:_list_inventories": _LISTING,
    "inventory_tools.py:_search_devices": (
        "KNOWN GAP: searches Nautobot through the inventory reader, records no nautobot:<source_id>"
    ),
    "inventory_tools.py:_get_device_attributes": (
        "KNOWN GAP: reads Nautobot through the inventory reader, records no nautobot:<source_id>"
    ),
    "neighbor_tools.py:_get_sources": (
        "KNOWN GAP: a catalogue answer, but the optional device lookup reads the inventory through "
        "the device resolver and records no device:<id>"
    ),
    "playbook_tools.py:_list_playbooks": "lists the playbook files shipped with the app: "
    + _STATIC,
    "released_workflow_tools.py:_list_released": _LISTING,
    "report_general_tools.py:_list_sources": "lists the report sources the user may use: "
    + _LISTING,
    "report_general_tools.py:_list_datasets": "a source's dataset catalogue: names and types only",
    "report_general_tools.py:_list_templates": _LISTING,
    "report_tools.py:_list_datasets": "a source's dataset catalogue: names and types only",
    "report_tools.py:_describe_dataset": "a source's dataset catalogue: names and types only",
    "report_tools.py:_list_reports": _LISTING,
    "report_tools.py:_get_report_results": (
        "KNOWN GAP: reads one stored report snapshot by id and records no id of it"
    ),
    "report_tools.py:_propose_query": "validates a query the user is editing; proposes only: "
    + _UNSAVED,
    "report_tools.py:_propose_report_outline": "a proposal on the unsaved report: " + _UNSAVED,
    "report_tools.py:_propose_section_text": "a proposal on the unsaved report: " + _UNSAVED,
    "template_tools.py:_get_reference": _STATIC,
    "template_tools.py:_list_templates": _LISTING,
    "template_tools.py:_render_template": "renders the text of the open editor: " + _UNSAVED,
    "template_tools.py:_propose_template": "a proposal on the open editor: " + _UNSAVED,
    "workflow_notes_tools.py:_get_template": _STATIC,
    "workflow_tools.py:_get_reference": _STATIC,
    "workflow_tools.py:_get_recipes": _STATIC,
    "workflow_tools.py:_list_steps": "lists the step catalogue of the app: " + _STATIC,
    "workflow_tools.py:_get_step_schema": "a step's config schema from the catalogue: " + _STATIC,
    "workflow_tools.py:_list_references": _LISTING,
    "workflow_tools.py:_validate_plan": "checks the plan the model passes in: " + _UNSAVED,
    "workflow_tools.py:_propose_workflow": "a proposal on the open canvas: " + _UNSAVED,
}


def _is_tool_call(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Tool"


def _names(node: ast.AST) -> set[str]:
    names: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            names.add(sub.id)
        elif isinstance(sub, ast.Attribute):
            names.add(sub.attr)
        elif isinstance(sub, ast.alias):
            names.add(sub.name)
    return names


def _handler_arg(call: ast.Call) -> ast.expr | None:
    if len(call.args) > 3:
        return call.args[3]
    return next((k.value for k in call.keywords if k.arg == "handler"), None)


def _function_names(tree: ast.AST) -> dict[str, set[str]]:
    """Every function of the module (nested ones too), by name, with the names its body uses."""
    functions: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            functions.setdefault(node.name, set()).update(_names(node))
    return functions


def _tables(tree: ast.AST) -> set[str]:
    """Async functions that end a tuple of a table (``(name, Model, handler)``): the handlers a
    ``Tool(...)`` loop reads from it. Handlers are coroutines; sync helpers in a table are not."""
    coroutines = {n.name for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef)}
    listed: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None:
            for row in ast.walk(node.value):
                if isinstance(row, ast.Tuple) and row.elts and isinstance(row.elts[-1], ast.Name):
                    if row.elts[-1].id in coroutines:
                        listed.add(row.elts[-1].id)
    return listed


def _handlers(tree: ast.AST) -> list[str | None]:
    """The handler of every ``Tool(...)``: a function name, or ``None`` when it cannot be told."""
    functions = _function_names(tree)
    found: list[str | None] = []
    table_sites = 0
    for node in ast.walk(tree):
        if not _is_tool_call(node):
            continue
        handler = _handler_arg(node)  # type: ignore[arg-type]
        if isinstance(handler, ast.Name) and handler.id in functions:
            found.append(handler.id)
        elif isinstance(handler, ast.Name):
            table_sites += 1  # a loop variable over a table of handlers
        else:
            found.append(None)
    if table_sites:
        found.extend(sorted(_tables(tree) - set(f for f in found if f)) or [None])
    return found


def reaches_recorder(tree: ast.AST, handler: str) -> bool:
    """Whether ``handler`` can reach a recorder through the functions of the module."""
    functions = _function_names(tree)
    seen: set[str] = set()
    todo = [handler]
    while todo:
        name = todo.pop()
        seen.add(name)
        used = functions.get(name, set())
        if used & RECORDERS:
            return True
        todo.extend(u for u in used if u in functions and u not in seen)
    return False


def handlers_of_source(text: str) -> dict[str, bool]:
    """``handler`` of every tool a module's source builds, and whether it reaches a recorder
    (``None`` stands for a handler the walk cannot resolve, which never passes)."""
    tree = ast.parse(text)
    return {
        str(handler): handler is not None and reaches_recorder(tree, handler)
        for handler in _handlers(tree)
    }


def _tool_handlers() -> dict[str, bool]:
    """``module.py:handler`` of every tool a module builds, and whether it reaches a recorder."""
    return {
        f"{path.name}:{handler}": records
        for path in sorted(TOOLS.glob("*.py"))
        for handler, records in handlers_of_source(path.read_text()).items()
    }


def test_every_tool_records_or_is_exempt_with_a_reason() -> None:
    missing = [k for k, records in _tool_handlers().items() if not records and k not in EXEMPT]
    assert not missing, (
        f"these tools reach no audit-ref recorder (REFERENCE.md §3): {missing}; "
        "record the source or object id, or add the tool to EXEMPT with its reason"
    )


def test_the_exempt_list_is_not_stale() -> None:
    tools = _tool_handlers()
    stale = [k for k in EXEMPT if k not in tools or tools[k]]
    assert not stale, f"these tools record now or no longer exist; remove them: {stale}"


def test_every_exemption_has_a_reason() -> None:
    assert all(len(reason) > 20 for reason in EXEMPT.values())


# -- the guard's own rule, on small modules --------------------------------------------------------

TWO_TOOLS = """
async def _a(ctx, args):
    ctx.audit_refs.add("x:1")

async def _b(ctx, args):
    return None

TOOLS = [Tool("a", "d", M, _a), Tool("b", "d", M, _b)]
"""


def test_a_module_with_two_tools_where_one_forgets_the_ref_fails_for_that_tool() -> None:
    assert handlers_of_source(TWO_TOOLS) == {"_a": True, "_b": False}


def test_a_recorder_reached_through_a_helper_of_the_module_counts() -> None:
    source = """
def _record(ctx):
    record_nautobot_source(ctx, None)

async def _h(ctx, args):
    _record(ctx)

T = Tool("h", "d", M, _h)
"""
    assert handlers_of_source(source) == {"_h": True}


def test_a_recorder_only_a_sibling_tool_reaches_does_not_count() -> None:
    source = """
async def _a(ctx, args):
    sources_or_error(ctx)

async def _b(ctx, args):
    return await _unrelated(ctx)

async def _unrelated(ctx):
    return 1

T = [Tool("a", "d", M, _a), Tool(name="b", description="d", input_model=M, handler=_b)]
"""
    assert handlers_of_source(source) == {"_a": True, "_b": False}


def test_the_handlers_of_a_table_are_checked_one_by_one() -> None:
    source = """
async def _good(ctx, args):
    ctx.audit_refs.add("x")

async def _bad(ctx, args):
    return None

def _helper(x):
    return x

_TOOLS = (("good", M, _good), ("bad", M, _bad), ("helper", M, _helper))

def build():
    return [Tool(name, "d", model, handler) for name, model, handler in _TOOLS]
"""
    assert handlers_of_source(source) == {"_bad": False, "_good": True}


def test_a_closure_handler_reaches_what_its_body_reaches() -> None:
    source = """
def _tool(name, query):
    async def handler(ctx, args):
        record_nautobot_source(ctx, None)
    return Tool(name, "d", M, handler)
"""
    assert handlers_of_source(source) == {"handler": True}


def test_a_handler_that_cannot_be_resolved_never_passes() -> None:
    assert handlers_of_source("T = Tool('a', 'd', M, lambda ctx, args: 1)") == {"None": False}
    assert handlers_of_source("T = Tool('a', 'd', M, build())") == {"None": False}


def test_a_loop_over_handlers_that_are_not_in_a_table_never_passes() -> None:
    source = """
def build(handlers):
    return [Tool(n, "d", M, h) for n, h in handlers]
"""
    assert handlers_of_source(source) == {"None": False}

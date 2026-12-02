"""Guards G9, G10 and G16 (AT14-01, AT14-06, AT10-06): the tool documents follow the code.

* G9: the generated catalogue in ``doc/ai_toolchain/REFERENCE.md`` is what the code produces.
* G10: every tool of Ask the Net is named in the help the user reads
  (``frontend/.../ask-the-net/constants/help-content.ts``).
* G16: every backticked tool-like name in the normative documents is a tool that exists (or is on
  the reviewed list of names that only look like one). The design log is exempt.
"""

from __future__ import annotations

import re
import runpy
from pathlib import Path

import pytest

from services.ai_assistant import tool_catalogue as catalogue
from services.ai_assistant.general_capabilities import CAPABILITIES, known_general_tool_names
from tests.unit.test_ai_tool_naming import _NOT_TOOLS, _PARAMETERS, _VERBS

ROOT = Path(__file__).resolve().parents[3]
REFERENCE = ROOT / "doc" / "ai_toolchain" / "REFERENCE.md"
HELP = (
    ROOT
    / "frontend"
    / "src"
    / "components"
    / "features"
    / "ask-the-net"
    / "constants"
    / "help-content.ts"
)
GENERATOR = ROOT / "backend" / "scripts" / "gen_ai_tool_catalogue.py"

# The documents that state what is true now: the reference, the assistant's own document and the
# feature notes. The design log (``ai_toolchain/LOG.md``) and the index are exempt.
DOCS = ROOT / "doc"
NORMATIVE_DOCUMENTS = (
    REFERENCE,
    DOCS / "ai_integration" / "AI_ASSISTANT.md",
    *sorted(
        path
        for path in (DOCS / "ai_toolchain").glob("*.md")
        if path.name not in {"LOG.md", "REFERENCE.md"}
    ),
)

# Names that start with a verb and sit in backticks but are not tools that exist, each with its
# reason. A name on a list must still appear in a normative document (the second test), so a list
# cannot rot.
CODE_SYMBOLS = {
    "check_agent": "a failure hint of the route-to-agent step",
    "check_command": "a function of command_policy.py",
    "check_commands": "a function of command_policy.py",
    "check_platform": "a failure hint of a read step",
    "check_probe_command": "a function of command_policy.py",
    "check_probe_target": "a function of command_policy.py",
    "compare_access_denied": "an error code of the comparison route",
    "compare_result": "a proposal kind and handle kind (the card), not a tool",
    "describe_condition_tree": "a function of the inventory filter",
    "fetch_virtual_chassis": "a function of libs/nautobot_read",
    "find_devices_by_primary_ip": "a function of device_access.py",
    "find_files_named": "a function of the file comparison reader",
    "get_configs": "an operation code of a transfer step",
    "get_epgs": "a method of the ACI details service",
    "get_facts": "a function of pybatfish",
    "get_snapshot": "a method of the report reader",
    "get_vrf_scopes": "a method of the ACI details service",
    "list_all": "a method of the Nautobot library client",
    "list_page": "a method of the Nautobot library client",
    "parse_csv_rows": "a function of services/csv_lookup",
    "parse_errors": "a field of the device-command route's response",
    "parse_ipv4_literal": "a function that parses a strict IPv4 address",
    "parse_stored_text": "a function of the neighbour tools",
    "query_init_issues": "a helper of query_helpers.py",
    "query_parse_warnings": "a helper of query_helpers.py",
    "resolve_batfish_connection": "a function of the Batfish source service",
    "resolve_by_ip": "a method of the device resolver",
    "resolve_device_ref": "a function of device_access.py",
    "resolve_general_grants": "a function of the capability table",
    "resolve_pyats_os": "a function of services/network/pyats",
    "resolve_without_address": "a function of the neighbour comparison",
    "run_batched": "a function of the workflow steps",
    "run_budget_seconds": "a function of the device-command service",
    "run_commands": "the operation of the run-command step",
    "run_git_workflow_step": "a function of the git workflow steps",
    "run_inputs": "a field of a workflow run",
    "run_target_query": "a function of the neighbour tools",
    "run_viewer": "the name of a surface",
    "search_lines": "an operation of the killable regex child",
    "start_node": "a parameter of a Batfish question",
    "summarize_interfaces": "a function of batfish_shaping.py",
    "trigger_ai_run": "a method of the run service",
    "validate_device_host": "a function of device_access.py",
    "validate_reference_inputs": "a function of the run service",
}
# Tool names that were designed, renamed or removed and that a note mentions as history.
NOT_BUILT_OR_GONE = {
    "execute_command": "an example of a forbidden tool name in an injected instruction",
    "find_host": "removed 2026-12-01 (D7-b); the client data and ACI tools replace it",
    "get_device_history": "planned, not built (AI_ASSISTANT.md §20)",
    "get_documented_neighbors": "a design name; the Nautobot tools read the cabling (§44)",
    "get_organisation_reference": "never built and dropped from the design (D12-c)",
    "get_run_status": "a name in a design table; get_run is the tool",
    "propose_show_command": "an example name in a design note, never built",
    "run_query": "the old name of preview_report_query, kept for history",
    "trigger_run": "an example of a forbidden tool name in an injected instruction",
}
LOOKS_LIKE_A_TOOL = {**CODE_SYMBOLS, **NOT_BUILT_OR_GONE}

_BACKTICKED = re.compile(r"`([a-z][a-z0-9]*(?:_[a-z0-9]+)+)`")


def _tool_like_names(text: str) -> set[str]:
    return {name for name in _BACKTICKED.findall(text) if name.split("_", 1)[0] in _VERBS}


def _block(text: str) -> str:
    module = runpy.run_path(str(GENERATOR))
    return module["split_document"](text)[1]


# -- G9: the catalogue is generated and current --------------------------------------------------


def test_the_catalogue_in_the_reference_is_what_the_code_produces() -> None:
    text = REFERENCE.read_text(encoding="utf-8")

    assert _block(text).strip() == catalogue.render_catalogue().strip()


def test_the_generator_leaves_a_current_document_alone_and_rewrites_a_stale_one() -> None:
    module = runpy.run_path(str(GENERATOR))
    text = REFERENCE.read_text(encoding="utf-8")

    assert module["render_document"](text) == text
    stale = text.replace("`get_routes`", "`get_route`", 1)
    assert module["render_document"](stale) == text  # rewritten from the code, not kept


def test_a_document_without_exactly_one_block_is_refused() -> None:
    module = runpy.run_path(str(GENERATOR))

    with pytest.raises(SystemExit):
        module["split_document"]("no block here")


def test_every_tool_of_every_surface_is_in_the_catalogue_once_per_surface() -> None:
    body = _block(REFERENCE.read_text(encoding="utf-8"))
    listed = re.findall(r"^\| `([a-z0-9_]+)` \|", body, flags=re.MULTILINE)

    assert set(listed) == catalogue.every_tool_name()
    assert len(listed) == len(
        [tool for section in catalogue.catalogue_sections() for tool in section.tools]
    )


def test_the_catalogue_covers_the_capability_table() -> None:
    assert known_general_tool_names() <= catalogue.every_tool_name()
    named = {entry.name for entry, _tools in catalogue.general_tools_by_capability()}
    assert named <= {entry.name for entry in CAPABILITIES}


def test_a_tool_description_gives_its_summary_and_its_needs() -> None:
    description = "Routes from the model. Use it for next hops. Needs the addresses switch."

    assert catalogue.summary_of(description) == "Routes from the model."
    assert catalogue.needs_of(description) == "Needs the addresses switch."
    assert catalogue.needs_of("Routes from the model.") == "-"
    assert catalogue.summary_of("One sentence") == "One sentence"


def test_a_pipe_in_a_description_does_not_break_the_table() -> None:
    assert catalogue._cell("a | b") == "a \\| b"


def test_a_capability_says_what_grants_it() -> None:
    by_name = {entry.name: entry for entry in CAPABILITIES}

    assert catalogue.grant_of(by_name["batfish"]) == "`sources.batfish:query`"
    device = catalogue.grant_of(by_name["device_commands"])
    assert "`netmiko:execute`" in device and "content switch" in device
    assert "`AI_DEVICE_COMMANDS_ENABLED`" in device
    assert catalogue.grant_of(by_name["modelled_neighbors"]) == "with `batfish`"


def test_a_capability_with_alternatives_names_them() -> None:
    entry = next(entry for entry in CAPABILITIES if entry.requires_any)

    grant = catalogue.grant_of(entry)

    assert "with one of " in grant
    assert all(f"`{name}`" in grant for name in entry.requires_any)


# -- G10: the help names every tool --------------------------------------------------------------


def test_every_tool_of_ask_the_net_is_named_in_the_help() -> None:
    help_text = HELP.read_text(encoding="utf-8")

    missing = sorted(
        name
        for name in known_general_tool_names()
        if re.search(rf"\b{re.escape(name)}\b", help_text) is None
    )

    assert missing == []


# -- G16: the normative documents name only tools that exist -------------------------------------


def test_the_normative_documents_name_only_tools_that_exist() -> None:
    known = catalogue.every_tool_name() | _PARAMETERS | _NOT_TOOLS | set(LOOKS_LIKE_A_TOOL)

    unknown = {
        (path.name, name)
        for path in NORMATIVE_DOCUMENTS
        for name in _tool_like_names(path.read_text(encoding="utf-8"))
        if name not in known
    }

    assert unknown == set()


def test_every_reviewed_lookalike_still_appears_in_a_normative_document() -> None:
    named = set().union(
        *(_tool_like_names(path.read_text(encoding="utf-8")) for path in NORMATIVE_DOCUMENTS)
    )

    assert set(LOOKS_LIKE_A_TOOL) - named == set()


def test_a_reviewed_lookalike_is_not_a_tool() -> None:
    assert set(LOOKS_LIKE_A_TOOL) & catalogue.every_tool_name() == set()
    assert set(CODE_SYMBOLS) & set(NOT_BUILT_OR_GONE) == set()


def test_the_exempt_documents_are_the_log_and_the_index_only() -> None:
    names = {path.name for path in NORMATIVE_DOCUMENTS}

    assert "LOG.md" not in names and "AI_TOOL_CHAIN.md" not in names
    assert {"REFERENCE.md", "AI_ASSISTANT.md", "batfish.md", "playbooks.md"} <= names

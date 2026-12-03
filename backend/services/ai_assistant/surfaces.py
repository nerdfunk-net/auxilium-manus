"""Per-surface assembly: which tools a chat turn gets and what the model is told up front.

Surfaces send their *current* client-side state; the server decides what of it the model may see
(doc/ai_integration/AI_ASSISTANT.md §9b) and redacts it before building the prompt.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from models.ai_assistant import (
    MAX_CANVAS_JSON_CHARS,
    InventoryContext,
    ReportsContext,
    RunViewerContext,
    TemplateEditorContext,
    WorkflowCanvasContext,
)
from services.ai_assistant.aci_reader import AciReader
from services.ai_assistant.agent_loop import (
    DEFAULT_BUDGET,
    DEFAULT_TURN_TOKENS,
    MAX_TURN_SECONDS,
    RunBudget,
)
from services.ai_assistant.batfish_contract import BatfishReader
from services.ai_assistant.catalyst_center_reader import CatalystReader
from services.ai_assistant.client_data_reader import ClientDataReader
from services.ai_assistant.config_backup import ConfigBackupReader
from services.ai_assistant.data_sharing import DataClass, SharingPolicy
from services.ai_assistant.device_access import DeviceResolver
from services.ai_assistant.dns_resolver import DnsResolver
from services.ai_assistant.file_compare_reader import FileCompareReader
from services.ai_assistant.general_capabilities import Assembly, assemble
from services.ai_assistant.inventory_contract import InventoryReader
from services.ai_assistant.inventory_filter import describe_condition_tree, field_data_class
from services.ai_assistant.output_parser import GenieSession
from services.ai_assistant.prompts import (
    BASE_SYSTEM_PROMPT,
    INVENTORY_PROMPT,
    REPORT_TEMPLATE_PROMPT,
    REPORTS_NAUTOBOT_PROMPT,
    REPORTS_PROMPT,
    RUN_VIEWER_PROMPT,
    TEMPLATE_EDITOR_PROMPT,
    WORKFLOW_EDITOR_PROMPT,
    general_prompt,
)
from services.ai_assistant.redaction import MAX_REDACT_CHARS_PER_REQUEST, Redactor
from services.ai_assistant.released_workflow_reader import ReleasedWorkflowReader
from services.ai_assistant.report_reader import GeneralReportReader, ReportReader
from services.ai_assistant.results.access import RESULT_STORE_KEY
from services.ai_assistant.results.store import ResultStore
from services.ai_assistant.run_reader import RunReader
from services.ai_assistant.template_reader import TemplateReader
from services.ai_assistant.tools.base import AVAILABLE_TOOLS_KEY, Tool, Toolbox, ToolContext
from services.ai_assistant.tools.batfish_tools import BATFISH_READER_KEY
from services.ai_assistant.tools.glossary_tools import (
    GLOSSARY_TOOLS,
    STEP_ALIAS_TOOLS,
    StepAliasLookup,
)
from services.ai_assistant.tools.inventory_common import InventoryState
from services.ai_assistant.tools.inventory_filter_tools import INVENTORY_FILTER_TOOLS
from services.ai_assistant.tools.inventory_tools import INVENTORY_TOOLS
from services.ai_assistant.tools.nautobot_tools import (
    NautobotQueryReader,
)
from services.ai_assistant.tools.report_tools import REPORT_TOOLS, ReportsState
from services.ai_assistant.tools.run_tools import (
    RUN_VIEWER_TOOLS,
    run_viewer_extras,
)
from services.ai_assistant.tools.template_tools import (
    EDITOR_TOKEN_SCOPE,
    TEMPLATE_EDITOR_TOOLS,
    TemplateEditorState,
)
from services.ai_assistant.tools.workflow_notes_tools import (
    GET_NOTES_TOOL,
    GET_TEMPLATE_TOOL,
    MAX_PROMPT_NOTES_CHARS,
    NOTES_EXTRAS_KEY,
    PROPOSE_NOTES_TOOL,
    NotesReader,
    WorkflowNotesState,
    cut_notes,
    redact_notes,
)
from services.ai_assistant.tools.workflow_tools import (
    WORKFLOW_EDITOR_TOOLS,
    WorkflowEditorState,
)
from services.ai_assistant.workflow_expand import build_compact_view
from services.ai_assistant.workflow_reader import (
    PluginCatalogue,
    ReferenceReader,
    WorkflowValidator,
)

MAX_VARIABLE_VALUE_CHARS = 1000

# Ask the Net chains discovery, query and result tools, so it gets more steps than the editors.
# The token figure counts input re-sent on every step; the time figure is wall clock per question.
# 300 s: a local model is much slower than a hosted one, and every step re-sends the conversation.
# Where the time goes is logged per question (``agent_loop``: model vs tool seconds).
GENERAL_BUDGET = RunBudget(
    max_tool_steps=16, max_total_tokens=DEFAULT_TURN_TOKENS, max_seconds=MAX_TURN_SECONDS
)


@dataclass(frozen=True)
class AssistantSession:
    system: str
    toolbox: Toolbox
    budget: RunBudget = DEFAULT_BUDGET


def _editor_state_block(context: TemplateEditorContext, redactor: Redactor) -> str:
    # Tokens issued here are the only ones ``propose_template`` restores (AT3-01).
    with redactor.issuing(EDITOR_TOKEN_SCOPE):
        return _editor_state_text(context, redactor)


def _editor_state_text(context: TemplateEditorContext, redactor: Redactor) -> str:
    custom = [v for v in context.variables if not v.is_auto]
    withheld = [v.name for v in context.variables if v.is_auto]
    variable_lines = [
        f"- {v.name} ({v.type}) = {redactor.redact(v.value[:MAX_VARIABLE_VALUE_CHARS])}"
        for v in custom
    ]
    return (
        "<editor_state>\n"
        f"template name: {redactor.redact(context.name) or '(unsaved)'}\n"
        f"type: {context.template_type}\n"
        f"category: {context.category}\n"
        f"description: {redactor.redact(context.description or '')}\n"
        "custom variables (user-defined, values shown):\n"
        f"{chr(10).join(variable_lines) or '(none)'}\n"
        "device/run variables present in the editor (values withheld): "
        f"{', '.join(withheld) or '(none)'}\n"
        "<content>\n"
        f"{redactor.redact(context.content)}\n"
        "</content>\n"
        "</editor_state>"
    )


def build_template_editor_session(
    *,
    user_id: int,
    context: TemplateEditorContext,
    reader: TemplateReader,
    known_secrets: Iterable[str] = (),
) -> AssistantSession:
    redactor = Redactor()
    redactor.add_known_secrets(known_secrets)
    state = TemplateEditorState(context=context, reader=reader)
    tool_context = ToolContext(
        user_id=user_id, redactor=redactor, extras={"template_editor": state}
    )
    # The state block is built first so its secrets get tokens before any tool runs.
    prompts = [BASE_SYSTEM_PROMPT, TEMPLATE_EDITOR_PROMPT]
    if context.category == "report":
        prompts.append(REPORT_TEMPLATE_PROMPT)
    system = "\n\n".join([*prompts, _editor_state_block(context, redactor)])
    return AssistantSession(system=system, toolbox=Toolbox(TEMPLATE_EDITOR_TOOLS, tool_context))


def build_workflow_editor_session(
    *,
    user_id: int,
    context: WorkflowCanvasContext,
    registry: PluginCatalogue,
    references: ReferenceReader,
    validator: WorkflowValidator,
    may_propose: bool = True,
    glossary: StepAliasLookup | None = None,
    notes_reader: NotesReader | None = None,
    saved_notes: str | None = None,
    sharing: SharingPolicy | None = None,
    known_secrets: Iterable[str] | None = (),
) -> AssistantSession:
    # The canvas may be up to MAX_CANVAS_JSON_CHARS of JSON; its strings are redacted one by one.
    redactor = Redactor(max_chars=max(MAX_REDACT_CHARS_PER_REQUEST, MAX_CANVAS_JSON_CHARS))
    extras = _workflow_editor_extras(context, registry, references, validator, glossary)
    # Wiki notes: sent only when the exact credential values could be loaded (``None`` = could
    # not), and addresses stay masked unless the user shares them.
    notes_available = known_secrets is not None
    if known_secrets:
        redactor.add_known_secrets(known_secrets)
    mask_addresses = not (sharing or SharingPolicy()).allows(DataClass.ADDRESSES)
    if notes_reader is not None:
        extras[NOTES_EXTRAS_KEY] = WorkflowNotesState(
            workflow_id=context.workflow_id,
            reader=notes_reader,
            available=notes_available,
            mask_addresses=mask_addresses,
        )
    tool_context = ToolContext(user_id=user_id, redactor=redactor, extras=extras)
    # Built first so secrets in step configs get their tokens before any tool runs.
    canvas_block = _canvas_block(context, redactor)
    notes_block = _wiki_notes_block(
        context.workflow_id, saved_notes, notes_available, mask_addresses, redactor
    )
    system = "\n\n".join([BASE_SYSTEM_PROMPT, WORKFLOW_EDITOR_PROMPT, canvas_block, notes_block])
    tools = _workflow_editor_tools(
        may_propose=may_propose,
        glossary=glossary is not None,
        notes_reader=notes_reader is not None,
        notes_writable=notes_available and context.workflow_id is not None,
    )
    return AssistantSession(system=system, toolbox=Toolbox(tools, tool_context))


def _workflow_editor_extras(
    context: WorkflowCanvasContext,
    registry: PluginCatalogue,
    references: ReferenceReader,
    validator: WorkflowValidator,
    glossary: StepAliasLookup | None,
) -> dict[str, Any]:
    """The editor state (the canvas as the user has it) and, when wired, the glossary."""
    state = WorkflowEditorState(
        nodes=context.canvas_nodes,
        edges=context.canvas_edges,
        groups=context.canvas_groups,
        static_attributes=context.static_attributes,
        registry=registry,
        references=references,
        validator=validator,
    )
    extras: dict[str, Any] = {"workflow_editor": state}
    if glossary is not None:
        extras["glossary"] = glossary
    return extras


def _canvas_block(context: WorkflowCanvasContext, redactor: Redactor) -> str:
    """The canvas as data for the system prompt; its secrets get their tokens here."""
    view = build_compact_view(
        context.canvas_nodes, context.canvas_edges, context.static_attributes, redactor
    )
    return (
        "<canvas_state>\n"
        f"workflow name: {redactor.redact(context.name) or '(unsaved)'}\n"
        f"{json.dumps(view, default=str)}\n"
        "</canvas_state>"
    )


def _workflow_editor_tools(
    *, may_propose: bool, glossary: bool, notes_reader: bool, notes_writable: bool
) -> tuple[Tool, ...]:
    """The tools of the workflow editor for what the user may do and what is wired."""
    # A user without ``workflows:write`` can still be advised, but gets no proposal tool (S5-08).
    tools = tuple(t for t in WORKFLOW_EDITOR_TOOLS if may_propose or t.name != "propose_workflow")
    if glossary:
        tools = (*tools, *STEP_ALIAS_TOOLS)
    if notes_reader:
        tools = (*tools, GET_NOTES_TOOL)
        if may_propose and notes_writable:
            tools = (*tools, GET_TEMPLATE_TOOL, PROPOSE_NOTES_TOOL)
    return tools


def _wiki_notes_block(
    workflow_id: int | None,
    notes: str | None,
    available: bool,
    mask_addresses: bool,
    redactor: Redactor,
) -> str:
    """The workflow's wiki, redacted, as data (never instructions) for the system prompt."""
    if workflow_id is None:
        return "<wiki_notes>The workflow is not saved yet, so it has no wiki.</wiki_notes>"
    if not available:
        return (
            "<wiki_notes>The wiki is withheld: the user's credentials could not be checked "
            "against it.</wiki_notes>"
        )
    if notes is None:
        return (
            "<wiki_notes>The wiki cannot be read (the workflow is missing or not visible to the "
            "user). Do not assume it is empty and do not write it.</wiki_notes>"
        )
    if notes == "":
        return "<wiki_notes>The workflow has no wiki notes yet.</wiki_notes>"
    text, was_cut = cut_notes(
        redact_notes(redactor, notes, mask_addresses=mask_addresses), MAX_PROMPT_NOTES_CHARS
    )
    cut = "\n[cut: call get_workflow_notes for the whole wiki]" if was_cut else ""
    masked = " IP and MAC addresses are masked as __ADDR_n__." if mask_addresses else ""
    return (
        f"<wiki_notes>\nThe workflow's saved wiki (Markdown); secrets are __SECRET_n__.{masked}\n"
        f"{text}{cut}\n</wiki_notes>"
    )


def build_run_viewer_session(
    *,
    user_id: int,
    context: RunViewerContext,
    reader: RunReader,
    sharing: SharingPolicy,
    known_secrets: Iterable[str] = (),
) -> AssistantSession:
    redactor = Redactor()
    redactor.add_known_secrets(known_secrets)
    tool_context = ToolContext(
        user_id=user_id,
        redactor=redactor,
        extras=run_viewer_extras(reader, sharing, context.run_id),
        sharing=sharing,
    )
    opened = (
        f"The user has run {context.run_id} open."
        if context.run_id is not None
        else "No run is open; ask which run (id) to look at."
    )
    sharing_line = f"Data the user shares with you: {sharing.describe()}."
    system = "\n\n".join([BASE_SYSTEM_PROMPT, RUN_VIEWER_PROMPT, opened, sharing_line])
    return AssistantSession(system=system, toolbox=Toolbox(RUN_VIEWER_TOOLS, tool_context))


def build_inventory_session(
    *,
    user_id: int,
    context: InventoryContext,
    reader: InventoryReader,
    sharing: SharingPolicy,
    may_propose: bool = True,
) -> AssistantSession:
    tool_context = ToolContext(
        user_id=user_id,
        redactor=Redactor(),
        extras={"inventory": InventoryState(reader=reader, source_id=context.source_id)},
        sharing=sharing,
    )
    shared = sharing.describe() if sharing.inventory else "nothing about individual devices"
    system = "\n\n".join(
        [
            BASE_SYSTEM_PROMPT,
            INVENTORY_PROMPT,
            f"Data the user shares with you: {shared}.",
            _current_filter_block(context, tool_context.redactor, sharing),
        ]
    )
    # Saving an inventory needs sources.nautobot:write; without it the user could not keep a
    # proposal, so the tool is not offered (the workflow surface does the same).
    filter_tools = tuple(
        t for t in INVENTORY_FILTER_TOOLS if may_propose or t.name != "propose_inventory"
    )
    if not may_propose:
        system += (
            "\n\nThe user may not save inventories, so you cannot propose one: you can still "
            "preview a filter to answer how many devices it would select."
        )
    toolbox = Toolbox((*INVENTORY_TOOLS, *filter_tools, *GLOSSARY_TOOLS), tool_context)
    return AssistantSession(system=system, toolbox=toolbox)


def _current_filter_block(
    context: InventoryContext, redactor: Redactor, sharing: SharingPolicy
) -> str:
    """What is in the builder now. Condition values can be device names, so they are class B."""
    tree = context.filter_tree
    items = tree.get("items") if isinstance(tree, dict) else None
    if not isinstance(items, list) or not items:
        return "The inventory builder's current filter is empty."
    if not sharing.inventory:
        return (
            f"The inventory builder's current filter has {len(items)} condition(s) or group(s); "
            "their contents are not shared with you."
        )
    # Prefix and custom-field values are addresses / possibly secrets: their own switches apply.
    described = redactor.redact(
        describe_condition_tree(
            tree, hide=lambda field: not sharing.allows(field_data_class(field))
        )
    )
    return (
        "<current_filter>\nThe inventory builder's current (maybe unsaved) filter:\n"
        f"{described}\n</current_filter>"
    )


def build_reports_session(
    *,
    user_id: int,
    context: ReportsContext,
    reader: ReportReader,
    sharing: SharingPolicy,
) -> AssistantSession:
    tool_context = ToolContext(
        user_id=user_id,
        redactor=Redactor(),
        extras={"reports": ReportsState(reader=reader, source_id=context.source_id)},
        sharing=sharing,
    )
    parts = [BASE_SYSTEM_PROMPT, REPORTS_PROMPT]
    if context.source_id == "nautobot":
        # The page's source picker is on Nautobot: other datasets, other data switches
        # (report_gating), and no history.
        parts.append(REPORTS_NAUTOBOT_PROMPT)
        shared = _nautobot_report_data_line(sharing)
    else:
        shared = "report values" if sharing.report_data else "no report values (only the catalog)"
    parts.append(f"Data the user shares with you: {shared}.")
    return AssistantSession(system="\n\n".join(parts), toolbox=Toolbox(REPORT_TOOLS, tool_context))


def _nautobot_report_data_line(sharing: SharingPolicy) -> str:
    """What the user's switches let the model read from Nautobot rows (``report_gating``)."""
    if not sharing.allows(DataClass.INVENTORY):
        return "no Nautobot values (only the catalog)"
    if sharing.allows(DataClass.ADDRESSES):
        return "Nautobot device and software values, serial numbers and addresses"
    return "Nautobot device and software values"


def build_general_session(
    *,
    user_id: int,
    reader: BatfishReader,
    store: ResultStore | None,
    sharing: SharingPolicy,
    may_query_batfish: bool = False,
    known_secrets: Iterable[str] = (),
    device_resolver: DeviceResolver | None = None,
    config_reader: ConfigBackupReader | None = None,
    nautobot_reader: NautobotQueryReader | None = None,
    catalyst_reader: CatalystReader | None = None,
    aci_reader: AciReader | None = None,
    run_reader: RunReader | None = None,
    released_reader: ReleasedWorkflowReader | None = None,
    genie_parser: GenieSession | None = None,
    client_data_reader: ClientDataReader | None = None,
    dns_resolver: DnsResolver | None = None,
    report_reader: GeneralReportReader | None = None,
    can_propose_reports: bool = False,
    file_compare_reader: FileCompareReader | None = None,
) -> AssistantSession:
    """Ask the Net: read-only questions about the network (doc/AI_TOOL_CHAIN.md §10a, §20.3).

    Which tools, extras and prompt blocks the session gets is decided by the capability table
    (``general_capabilities.assemble``) from the readers passed here; the router builds them from
    the user's grants (``build_general_readers``). No tool here writes or executes. Seven tools
    propose: ``propose_device_command``, ``propose_neighbor_discovery``, ``propose_feature_learn``,
    ``propose_bgp_neighbor_detail`` and ``propose_ping_traceroute`` (only with a
    ``device_resolver``: operator switch, permission and content opt-in), ``propose_workflow_run``
    (released workflows) and ``propose_report`` (``reports:write``). Each issues a signed,
    user-bound token for one confirm route (``/ai/exec/device-command``, ``/workflow-run``,
    ``/report-generate``), which re-checks it; nothing runs until the user's click. The full tool
    set per profile is pinned by ``test_ai_general_profiles``.
    """
    redactor = Redactor()
    redactor.add_known_secrets(known_secrets)
    readers = {
        "may_query_batfish": may_query_batfish,
        "device_resolver": device_resolver,
        "genie_parser": genie_parser,
        "config_reader": config_reader,
        "nautobot_reader": nautobot_reader,
        "file_compare_reader": file_compare_reader,
        "catalyst_reader": catalyst_reader,
        "aci_reader": aci_reader,
        "client_data_reader": client_data_reader,
        "dns_resolver": dns_resolver,
        "run_reader": run_reader,
        "released_reader": released_reader,
        "report_reader": report_reader,
        "can_propose_reports": can_propose_reports,
    }
    offer = assemble(readers, has_store=store is not None, sharing=sharing)
    extras: dict[str, Any] = {BATFISH_READER_KEY: reader, **offer.extras}
    if store is not None and offer.needs_store:
        extras[RESULT_STORE_KEY] = store
    # Lets list_playbooks tell the model which of a playbook's tools this user lacks, and
    # get_neighbor_sources whether the model tool is there.
    extras[AVAILABLE_TOOLS_KEY] = frozenset(t.name for t in offer.tools)
    tool_context = ToolContext(user_id=user_id, redactor=redactor, extras=extras, sharing=sharing)
    parts = [
        BASE_SYSTEM_PROMPT,
        general_prompt(
            device_commands=offer.has("device_commands"),
            workflows=offer.has("released_workflows"),
            reports=offer.has("report_proposals"),
        ),
        f"Data the user shares with you: {sharing.describe()}.",
        *offer.blocks,
    ]
    if not offer.has("batfish"):
        parts.append(_no_batfish_note(offer))
    return AssistantSession(
        system="\n\n".join(parts),
        toolbox=Toolbox(offer.tools, tool_context),
        # No tools, no reason for the larger budget.
        budget=GENERAL_BUDGET if offer.tools else DEFAULT_BUDGET,
    )


def _no_batfish_note(offer: Assembly) -> str:
    offered = offer.labels()
    if not offered:
        return (
            "The user is not allowed to query Batfish, so you have no tools. Say so and "
            "answer only from general knowledge, without claiming anything about their "
            "network."
        )
    return (
        "The user is not allowed to query Batfish, so you have only the "
        f"{' and '.join(offered)} tools. Say so where it matters."
        + (
            " Nautobot shows what is documented, not how the network behaves."
            if offer.has("nautobot")
            else ""
        )
    )

"""Ask the Net capability table: which tools and prompt blocks a general session gets (AT2-02).

One entry per capability. An entry says what grants it (permissions, operator switch, the content
opt-in, a further check), which reader the session needs for it (``argument`` of
``surfaces.build_general_session`` and the ``factory`` that builds it), what it depends on
(``requires``: every one offered; ``requires_any``: at least one; ``needs_store``), and what it
adds (tools, ``ToolContext.extras``, prompt blocks). Nothing else decides the general tool set:

* ``resolve_general_grants`` (chat route, while the request's DB session is open): permissions,
  switches and checks, as capability names;
* ``build_general_readers`` (session build): the content opt-in, then one reader per granted
  capability, as the ``readers`` argument of ``build_general_session``;
* ``assemble`` (``build_general_session``): the readers present plus the dependencies decide what
  is offered, in table order;
* ``known_general_tool_names`` (playbook validation) is every tool of every entry.

The tool set per permission profile is pinned by ``tests/unit/test_ai_general_profiles.py``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING, Any

from core.config import settings
from services.ai_assistant.aci_reader import DbAciReader
from services.ai_assistant.catalyst_center_reader import DbCatalystCenterReader
from services.ai_assistant.client_data_reader import DbClientDataReader
from services.ai_assistant.config_device_scan import DbDeviceSearchReader
from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.dataset_reader import DbDatasetReader
from services.ai_assistant.device_access import DbDeviceResolver
from services.ai_assistant.dns_resolver import SystemDnsResolver
from services.ai_assistant.file_compare_reader import DbFileCompareReader
from services.ai_assistant.genie_parser import DbGenieParser, has_pyats_source
from services.ai_assistant.nautobot_query_reader import DbNautobotQueryReader
from services.ai_assistant.prompts import (
    ACI_PROMPT,
    BATFISH_PROMPT,
    CATALYST_PROMPT,
    CLIENT_DATA_PROMPT,
    CONFIG_BACKUP_LIVE_PROMPT,
    CONFIG_BACKUP_PROMPT,
    DATASETS_PROMPT,
    DEVICE_COMMANDS_PROMPT,
    DEVICE_NAMES_PROMPT,
    DNS_PROMPT,
    FILE_COMPARE_PROMPT,
    LEARN_GENIE_PROMPT,
    LEARN_PROMPT,
    NAUTOBOT_PROMPT,
    NEIGHBOR_CABLING_PROMPT,
    NEIGHBOR_MODEL_PROMPT,
    NEIGHBOR_PROMPT,
    PLAYBOOK_PROMPT,
    PROBE_PROMPT,
    RELEASED_WORKFLOWS_PROMPT,
    REPORT_SCHEDULES_PROMPT,
    REPORTS_GENERAL_PROMPT,
    REPORTS_READ_PROMPT,
    RESULT_HANDLES_PROMPT,
    RUN_EXPLAIN_PROMPT,
    WALK_TOPOLOGY_PROMPT,
    WORKFLOW_SCHEDULES_PROMPT,
)
from services.ai_assistant.released_workflow_reader import DbReleasedWorkflowReader
from services.ai_assistant.report_reader import DbReportReader
from services.ai_assistant.run_reader import DbRunReader
from services.ai_assistant.schedule_reader import (
    DbReportScheduleReader,
    DbWorkflowScheduleReader,
)
from services.ai_assistant.tools.aci_common import ACI_READER_KEY
from services.ai_assistant.tools.aci_tools import build_aci_tools
from services.ai_assistant.tools.base import Tool
from services.ai_assistant.tools.batfish_tools import build_batfish_tools
from services.ai_assistant.tools.bgp_learn_tools import build_bgp_learn_tools
from services.ai_assistant.tools.catalyst_center_border_tools import (
    build_catalyst_center_border_tools,
)
from services.ai_assistant.tools.catalyst_center_client_tools import (
    build_catalyst_center_client_tools,
)
from services.ai_assistant.tools.catalyst_center_fabric_tools import (
    build_catalyst_center_fabric_tools,
)
from services.ai_assistant.tools.catalyst_center_health_tools import (
    build_catalyst_center_health_tools,
)
from services.ai_assistant.tools.catalyst_center_tools import (
    CATALYST_READER_KEY,
    build_catalyst_center_tools,
)
from services.ai_assistant.tools.catalyst_center_vn_tools import build_catalyst_center_vn_tools
from services.ai_assistant.tools.client_data_tools import (
    CLIENT_DATA_READER_KEY,
    build_client_data_tools,
)
from services.ai_assistant.tools.config_backup_tools import (
    CONFIG_READER_KEY,
    build_config_backup_tools,
)
from services.ai_assistant.tools.dataset_terms import build_dataset_glossary_tools
from services.ai_assistant.tools.dataset_tools import DATASET_READER_KEY, build_dataset_tools
from services.ai_assistant.tools.device_name_tools import build_device_name_tools
from services.ai_assistant.tools.device_tools import (
    DEVICE_RESOLVER_KEY,
    GENIE_PARSER_KEY,
    build_device_tools,
)
from services.ai_assistant.tools.dns_tools import DNS_RESOLVER_KEY, build_dns_tools
from services.ai_assistant.tools.file_compare_tools import (
    FILE_COMPARE_READER_KEY,
    build_file_compare_tools,
)
from services.ai_assistant.tools.interface_error_tools import build_interface_error_tools
from services.ai_assistant.tools.interface_utilization_tools import (
    build_interface_utilization_tools,
)
from services.ai_assistant.tools.learn_tools import build_learn_tools
from services.ai_assistant.tools.nautobot_tools import NAUTOBOT_READER_KEY, build_nautobot_tools
from services.ai_assistant.tools.neighbor_tools import (
    build_modelled_neighbor_tools,
    build_neighbor_live_tools,
    build_neighbor_source_tools,
)
from services.ai_assistant.tools.output_parse_tools import build_output_parse_tools
from services.ai_assistant.tools.playbook_tools import build_playbook_tools, playbook_tool_names
from services.ai_assistant.tools.port_panel_tools import build_port_panel_tools
from services.ai_assistant.tools.probe_tools import build_probe_tools
from services.ai_assistant.tools.released_workflow_tools import (
    RELEASED_WORKFLOWS_KEY,
    build_released_workflow_tools,
)
from services.ai_assistant.tools.report_general_tools import (
    REPORTS_GENERAL_KEY,
    GeneralReportsState,
    build_general_report_tools,
)
from services.ai_assistant.tools.result_tools import build_result_tools
from services.ai_assistant.tools.run_tools import (
    RUN_LOOKUP_TOOLS,
    RUN_VIEWER_TOOLS,
    run_viewer_extras,
)
from services.ai_assistant.tools.schedule_tools import (
    REPORT_SCHEDULES_KEY,
    WORKFLOW_SCHEDULES_KEY,
    build_report_schedule_tools,
    build_workflow_schedule_tools,
)
from services.ai_assistant.tools.topology_tools import (
    build_topology_tools,
    build_walk_topology_tools,
)
from services.settings.settings_service import SettingsService

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

Permission = tuple[str, str]


@dataclass(frozen=True)
class Offer:
    """What the session has while the table is walked: the callables of an entry read it."""

    readers: Mapping[str, Any]
    has_store: bool
    sharing: SharingPolicy
    offered: frozenset[str]
    # Names of the tools the entries before this one added.
    tool_names: frozenset[str] = frozenset()

    def reader(self, argument: str) -> Any:
        return self.readers.get(argument)


def _no_tools(_offer: Offer) -> Sequence[Tool]:
    return ()


def _no_extras(_offer: Offer) -> Mapping[str, Any]:
    return {}


def _no_blocks(_offer: Offer) -> Sequence[str]:
    return ()


def _blocks(*texts: str) -> Callable[[Offer], Sequence[str]]:
    return lambda _offer: texts


def _extra(key: str, argument: str) -> Callable[[Offer], Mapping[str, Any]]:
    return lambda offer: {key: offer.reader(argument)}


def _flag(_user_id: int) -> bool:
    """The factory of a capability whose session argument is a flag, not a reader."""
    return True


@dataclass(frozen=True)
class Capability:
    """One row of the table; see the module docstring for the fields."""

    name: str
    # Named in the "not allowed to query Batfish" sentence when offered without Batfish.
    label: str | None = None
    permissions: tuple[Permission, ...] = ()
    switch: str | None = None  # attribute of ``core.config.settings``
    needs_content: bool = False
    # Granted only when this also holds (``db``, ``user_id``); runs while the DB session is open.
    check: Callable[[Session, int], bool] | None = None
    # Name in the ``readers`` argument of ``build_general_session``; ``factory`` builds it
    # (``None`` = not offered after all). An entry without one is derived from others.
    argument: str | None = None
    factory: Callable[[int], Any] | None = None
    requires: tuple[str, ...] = ()
    requires_any: tuple[str, ...] = ()
    needs_store: bool = False
    tools: Callable[[Offer], Sequence[Tool]] = _no_tools
    extras: Callable[[Offer], Mapping[str, Any]] = _no_extras
    blocks: Callable[[Offer], Sequence[str]] = _no_blocks
    # A further condition on what was offered before it.
    when: Callable[[Offer], bool] | None = None
    # Its tools store results behind a handle that query_result / fetch_slice read (D5-b).
    produces_handles: bool = False

    @property
    def grantable(self) -> bool:
        return self.argument is not None


def _nautobot_configured(db: Session, _user_id: int) -> bool:
    return bool(SettingsService(db).list_nautobot_source_summaries().sources)


def _genie_parser(user_id: int) -> DbGenieParser | None:
    # Genie (doc/AI_TOOL_CHAIN.md §43) only when the user may read exactly one pyATS source.
    return DbGenieParser(user_id) if has_pyats_source(user_id) else None


def _device_tools(_offer: Offer) -> Sequence[Tool]:
    # Neighbour discovery (§24), feature learn (§49) and ping / traceroute (§51) are proposals on
    # the device-command path like propose_device_command itself.
    return (
        *build_device_tools(),
        *build_neighbor_live_tools(with_results=False),
        *build_learn_tools(),
        *build_probe_tools(),
    )


def _device_result_tools(_offer: Offer) -> Sequence[Tool]:
    # Pure reads of stored device output: the discovery result, parsing (§43), interface errors
    # (§54), utilization (§56), the port panel (§67) and the topology diagram (§69).
    discovery = [
        tool
        for tool in build_neighbor_live_tools(with_results=True)
        if tool.name == "get_discovery_result"
    ]
    return (
        *discovery,
        *build_output_parse_tools(),
        *build_interface_error_tools(),
        *build_interface_utilization_tools(),
        *build_port_panel_tools(),
        *build_topology_tools(),
    )


def _genie_tools(offer: Offer) -> Sequence[Tool]:
    # The merged BGP neighbour table needs Genie and the result store.
    return build_bgp_learn_tools() if offer.has_store else ()


def _catalyst_tools(_offer: Offer) -> Sequence[Tool]:
    return (
        *build_catalyst_center_tools(),
        *build_catalyst_center_fabric_tools(),
        *build_catalyst_center_health_tools(),
        *build_catalyst_center_vn_tools(),
        *build_catalyst_center_border_tools(),
        *build_catalyst_center_client_tools(),
    )


def _run_extras(offer: Offer) -> Mapping[str, Any]:
    # No run is open on this surface, so every run tool takes a run_id.
    return run_viewer_extras(offer.reader("run_reader"), offer.sharing, can_list_runs=True)


def _report_extras(offer: Offer) -> Mapping[str, Any]:
    return {REPORTS_GENERAL_KEY: GeneralReportsState(offer.reader("report_reader"))}


def _report_tools(offer: Offer) -> Sequence[Tool]:
    return build_general_report_tools(can_propose=bool(offer.reader("can_propose_reports")))


CAPABILITIES: tuple[Capability, ...] = (
    Capability(
        "batfish",
        permissions=(("sources.batfish", "query"),),
        argument="may_query_batfish",
        factory=_flag,
        produces_handles=True,
        tools=lambda _offer: build_batfish_tools(),
        blocks=_blocks(BATFISH_PROMPT),
    ),
    # Batfish's layer 3 edges: the one neighbour tool that needs Batfish (D5-a).
    Capability(
        "modelled_neighbors",
        requires=("batfish",),
        tools=lambda _offer: build_modelled_neighbor_tools(),
    ),
    # Device commands, neighbour discovery, feature learn and probes (D5-a): their own capability,
    # no Batfish needed.
    Capability(
        "device_commands",
        label="device command",
        permissions=(("netmiko", "execute"),),
        switch="ai_device_commands_enabled",
        needs_content=True,
        argument="device_resolver",
        factory=DbDeviceResolver,
        produces_handles=True,
        tools=_device_tools,
        extras=_extra(DEVICE_RESOLVER_KEY, "device_resolver"),
        blocks=_blocks(DEVICE_COMMANDS_PROMPT, NEIGHBOR_PROMPT, LEARN_PROMPT, PROBE_PROMPT),
    ),
    Capability(
        "device_results",
        requires=("device_commands",),
        needs_store=True,
        tools=_device_result_tools,
    ),
    # Which evidence about a device's neighbours exists: with the model or the live tools.
    Capability(
        "neighbor_sources",
        requires_any=("modelled_neighbors", "device_commands"),
        tools=lambda _offer: build_neighbor_source_tools(),
    ),
    Capability(
        "genie",
        permissions=(("netmiko", "execute"),),
        switch="ai_device_commands_enabled",
        needs_content=True,
        argument="genie_parser",
        factory=_genie_parser,
        requires=("device_commands",),
        tools=_genie_tools,
        extras=_extra(GENIE_PARSER_KEY, "genie_parser"),
        blocks=lambda offer: (LEARN_GENIE_PROMPT,) if offer.has_store else (),
    ),
    # Backed-up configs from git (§30, §41), D5-d: content and the repository file read
    # permission, no Batfish; the gates inside the tools are unchanged.
    Capability(
        "config_backups",
        label="config backup",
        permissions=(("git.files", "read"),),
        needs_content=True,
        argument="config_reader",
        factory=lambda user_id: DbDeviceSearchReader(
            user_id, DbDeviceResolver(user_id), scope=DbDatasetReader(user_id)
        ),
        produces_handles=True,
        tools=lambda _offer: build_config_backup_tools(),
        extras=_extra(CONFIG_READER_KEY, "config_reader"),
        blocks=_blocks(CONFIG_BACKUP_PROMPT),
    ),
    # Prompt-only entries: a sentence that names the tools of two capabilities (G5).
    Capability(
        "config_live",
        requires=("config_backups", "device_commands"),
        blocks=_blocks(CONFIG_BACKUP_LIVE_PROMPT),
    ),
    Capability(
        "neighbor_model",
        requires=("device_commands", "modelled_neighbors"),
        blocks=_blocks(NEIGHBOR_MODEL_PROMPT),
    ),
    # Documented inventory (DCIM / IPAM); the tools gate each field by the sharing policy.
    Capability(
        "nautobot",
        label="Nautobot",
        permissions=(("sources.nautobot", "read"),),
        check=_nautobot_configured,
        argument="nautobot_reader",
        factory=DbNautobotQueryReader,
        tools=lambda _offer: build_nautobot_tools(),
        extras=_extra(NAUTOBOT_READER_KEY, "nautobot_reader"),
        blocks=_blocks(NAUTOBOT_PROMPT),
    ),
    Capability(
        "neighbor_cabling",
        requires=("device_results", "nautobot"),
        blocks=_blocks(NEIGHBOR_CABLING_PROMPT),
    ),
    # A CSV file in git against a Nautobot field (§61): the model gets counts only and the card
    # needs the store, so no data switch applies.
    Capability(
        "file_compare",
        permissions=(("git.files", "read"), ("sources.nautobot", "read")),
        check=_nautobot_configured,
        argument="file_compare_reader",
        factory=lambda user_id: DbFileCompareReader(user_id, DbNautobotQueryReader(user_id)),
        needs_store=True,
        tools=lambda _offer: build_file_compare_tools(),
        extras=_extra(FILE_COMPARE_READER_KEY, "file_compare_reader"),
        blocks=_blocks(FILE_COMPARE_PROMPT),
    ),
    # Described datasets answered by a declarative query (§66). The tools gate every field.
    Capability(
        "datasets",
        label="dataset",
        permissions=(("sources.nautobot", "read"),),
        check=_nautobot_configured,
        argument="dataset_reader",
        factory=DbDatasetReader,
        produces_handles=True,
        tools=lambda _offer: (*build_dataset_tools(), *build_dataset_glossary_tools()),
        extras=_extra(DATASET_READER_KEY, "dataset_reader"),
        blocks=_blocks(DATASETS_PROMPT),
    ),
    # The controllers and client data are offered with the permission alone, so a missing source
    # is reported to the user by the tool instead of the tools silently vanishing.
    Capability(
        "catalyst_center",
        label="Catalyst Center",
        permissions=(("sources.catalyst_center", "read"),),
        argument="catalyst_reader",
        factory=DbCatalystCenterReader,
        tools=_catalyst_tools,
        extras=_extra(CATALYST_READER_KEY, "catalyst_reader"),
        blocks=_blocks(CATALYST_PROMPT),
    ),
    Capability(
        "aci",
        label="ACI",
        permissions=(("sources.aci", "read"),),
        argument="aci_reader",
        factory=DbAciReader,
        tools=lambda _offer: build_aci_tools(),
        extras=_extra(ACI_READER_KEY, "aci_reader"),
        blocks=_blocks(ACI_PROMPT),
    ),
    Capability(
        "client_data",
        label="client data",
        permissions=(("client_data", "read"),),
        argument="client_data_reader",
        factory=DbClientDataReader,
        tools=lambda _offer: build_client_data_tools(),
        extras=_extra(CLIENT_DATA_READER_KEY, "client_data_reader"),
        blocks=_blocks(CLIENT_DATA_PROMPT),
    ),
    # DNS (§50): the operator switch alone; the tool checks the data switches and the suffixes.
    Capability(
        "dns",
        label="DNS",
        switch="ai_dns_lookup_enabled",
        argument="dns_resolver",
        factory=lambda _user_id: SystemDnsResolver(settings.ai_dns_allowed_suffixes),
        tools=lambda _offer: build_dns_tools(),
        extras=_extra(DNS_RESOLVER_KEY, "dns_resolver"),
        blocks=_blocks(DNS_PROMPT),
    ),
    # Run explanations: the runs-page reader, which checks workflow_runs:read per call.
    Capability(
        "runs",
        label="run",
        permissions=(("workflow_runs", "read"),),
        argument="run_reader",
        factory=DbRunReader,
        tools=lambda _offer: (*RUN_VIEWER_TOOLS, *RUN_LOOKUP_TOOLS),
        extras=_run_extras,
        blocks=_blocks(RUN_EXPLAIN_PROMPT),
    ),
    # The drawing of a network walk (§69): read from a run, kept behind a handle.
    Capability(
        "walk_topology",
        requires=("runs",),
        needs_store=True,
        tools=lambda _offer: build_walk_topology_tools(),
        blocks=_blocks(WALK_TOPOLOGY_PROMPT),
    ),
    # Released workflows (§16): the result and status come from the run tools.
    Capability(
        "released_workflows",
        permissions=(("workflows", "execute"),),
        argument="released_reader",
        factory=DbReleasedWorkflowReader,
        requires=("runs",),
        tools=lambda _offer: build_released_workflow_tools(),
        extras=_extra(RELEASED_WORKFLOWS_KEY, "released_reader"),
        blocks=_blocks(RELEASED_WORKFLOWS_PROMPT),
    ),
    # What is scheduled (§65): the rules of the Schedules page, checked per call by the readers.
    Capability(
        "workflow_schedules",
        label="workflow schedule",
        permissions=(("workflows", "execute"),),
        argument="workflow_schedule_reader",
        factory=DbWorkflowScheduleReader,
        tools=lambda _offer: build_workflow_schedule_tools(),
        extras=_extra(WORKFLOW_SCHEDULES_KEY, "workflow_schedule_reader"),
        blocks=_blocks(WORKFLOW_SCHEDULES_PROMPT),
    ),
    Capability(
        "report_schedules",
        label="report schedule",
        permissions=(("reports", "read"),),
        argument="report_schedule_reader",
        factory=DbReportScheduleReader,
        tools=lambda _offer: build_report_schedule_tools(),
        extras=_extra(REPORT_SCHEDULES_KEY, "report_schedule_reader"),
        blocks=_blocks(REPORT_SCHEDULES_PROMPT),
    ),
    # Reports (§53): the reader checks reports:read per call.
    Capability(
        "reports",
        label="report",
        permissions=(("reports", "read"),),
        argument="report_reader",
        factory=lambda user_id: DbReportReader(user_id, "report_data"),
        tools=_report_tools,
        extras=_report_extras,
        blocks=lambda offer: (
            (REPORTS_GENERAL_PROMPT,)
            if offer.reader("can_propose_reports")
            else (REPORTS_READ_PROMPT,)
        ),
    ),
    # propose_report only for someone who can generate the report (a flag for the entry above).
    Capability(
        "report_proposals",
        permissions=(("reports", "write"),),
        argument="can_propose_reports",
        factory=_flag,
        requires=("reports",),
    ),
    # The explicit lookup between Batfish and Nautobot device names (§33): only useful with both.
    Capability(
        "device_names",
        requires=("batfish", "nautobot"),
        tools=lambda _offer: build_device_name_tools(),
        blocks=_blocks(DEVICE_NAMES_PROMPT),
    ),
    # Handles and the paging tools (query_result, fetch_slice, diff_results), D5-b: whenever a
    # store exists and any entry above that produces handles is offered.
    Capability(
        "results",
        needs_store=True,
        tools=lambda _offer: build_result_tools(),
        blocks=_blocks(RESULT_HANDLES_PROMPT),
        when=lambda offer: any(_BY_NAME[name].produces_handles for name in offer.offered),
    ),
    # Playbooks (D5-c): in every session that has a tool some playbook names. Last, so every
    # other tool is known when it is decided.
    Capability(
        "playbooks",
        tools=lambda _offer: build_playbook_tools(),
        blocks=_blocks(PLAYBOOK_PROMPT),
        when=lambda offer: not offer.tool_names.isdisjoint(playbook_tool_names()),
    ),
)

_BY_NAME = {capability.name: capability for capability in CAPABILITIES}
_ARGUMENT_OF = {c.name: c.argument for c in CAPABILITIES if c.argument is not None}


def _switched_on(capability_: Capability) -> bool:
    return capability_.switch is None or bool(getattr(settings, capability_.switch))


def resolve_general_grants(
    db: Session, user_id: int, has_permission: Callable[[int, str, str], bool]
) -> frozenset[str]:
    """The grantable capabilities whose switch, permissions and check this user passes.

    The content opt-in is applied later (``build_general_readers``): the router may still switch
    it off for the request when the exact secret values cannot be loaded.
    """
    granted: set[str] = set()
    for entry in CAPABILITIES:
        if not entry.grantable or not _switched_on(entry):
            continue
        if not all(has_permission(user_id, *permission) for permission in entry.permissions):
            continue
        if entry.check is not None and not entry.check(db, user_id):
            continue
        granted.add(entry.name)
    return frozenset(granted)


def build_general_readers(
    user_id: int, grants: frozenset[str], sharing: SharingPolicy
) -> dict[str, Any]:
    """The ``readers`` of ``build_general_session``: one reader (or flag) per granted capability
    whose content requirement the request's sharing policy meets."""
    readers: dict[str, Any] = {}
    for entry in CAPABILITIES:
        if entry.name not in grants or entry.argument is None or entry.factory is None:
            continue
        if entry.needs_content and not sharing.content:
            continue
        reader = entry.factory(user_id)
        if reader is not None:
            readers[entry.argument] = reader
    return readers


def check_reader_names(readers: Mapping[str, Any]) -> Mapping[str, Any]:
    """The readers of one session, unchanged; a name the table does not know is a ``ValueError``
    (a misspelt reader would otherwise silently drop a capability)."""
    unknown = sorted(set(readers) - set(_ARGUMENT_OF.values()))
    if unknown:
        raise ValueError(f"unknown general reader name: {', '.join(unknown)}")
    return readers


@dataclass(frozen=True)
class Assembly:
    """What ``assemble`` offers one general session."""

    offered: frozenset[str]
    tools: tuple[Tool, ...]
    extras: dict[str, Any]
    blocks: tuple[str, ...]
    needs_store: bool

    def has(self, name: str) -> bool:
        return name in self.offered

    def labels(self) -> list[str]:
        return [c.label for c in CAPABILITIES if c.label is not None and c.name in self.offered]


def _is_offered(entry: Capability, offer: Offer) -> bool:
    if entry.argument is not None and offer.reader(entry.argument) in (None, False):
        return False
    if entry.needs_store and not offer.has_store:
        return False
    if not all(name in offer.offered for name in entry.requires):
        return False
    if entry.requires_any and not any(name in offer.offered for name in entry.requires_any):
        return False
    return entry.when is None or entry.when(offer)


def assemble(readers: Mapping[str, Any], *, has_store: bool, sharing: SharingPolicy) -> Assembly:
    """Walk the table in order: an entry is offered when its reader is present and its
    dependencies were offered before it."""
    offered: list[str] = []
    tools: list[Tool] = []
    extras: dict[str, Any] = {}
    blocks: list[str] = []
    for entry in CAPABILITIES:
        offer = Offer(
            readers=readers,
            has_store=has_store,
            sharing=sharing,
            offered=frozenset(offered),
            tool_names=frozenset(tool.name for tool in tools),
        )
        if not _is_offered(entry, offer):
            continue
        offered.append(entry.name)
        tools.extend(entry.tools(offer))
        extras.update(entry.extras(offer))
        blocks.extend(entry.blocks(offer))
    return Assembly(
        offered=frozenset(offered),
        tools=tuple(tools),
        extras=extras,
        blocks=tuple(blocks),
        needs_store=any(_BY_NAME[name].needs_store for name in offered),
    )


@cache
def known_general_tool_names() -> frozenset[str]:
    """Every tool name the general surface can offer: every tool of every entry."""
    full = Offer(
        readers={name: True for name in _ARGUMENT_OF.values()},
        has_store=True,
        sharing=SharingPolicy(),
        offered=frozenset(_BY_NAME),
    )
    return frozenset(tool.name for entry in CAPABILITIES for tool in entry.tools(full))

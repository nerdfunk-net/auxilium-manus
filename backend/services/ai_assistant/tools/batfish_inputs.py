"""Input models of the Ask the Net Batfish tools (doc/AI_TOOL_CHAIN.md §10a).

Every value that reaches Batfish is bounded and validated here: node and interface names against
a character set (no regex or specifier syntax), IPs and prefixes with ``ipaddress``, protocols
and prefix-match types from closed lists. The tools in ``batfish_tools.py`` (and the device-name
and neighbour tools) take these models; nothing here talks to Batfish (AT4-02).
"""

from __future__ import annotations

import ipaddress
from typing import Annotated, Literal, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from services.ai_assistant.batfish_contract import DEFAULT_FACT_KEYS, FactKey
from services.ai_assistant.tools.batfish_shaping import (
    InterfaceStatus,
    ParseSection,
)
from services.ai_assistant.tools.inputs import VrfName

MAX_NODES = 10
MAX_TRACES = 10
DEFAULT_TRACES = 5


NodeName = Annotated[
    str,
    StringConstraints(
        # Not lower-cased here: the reader matches the name against the snapshot's nodes and
        # reports the rewrite (``nodes_resolved``) with the user's own spelling.
        strip_whitespace=True,
        min_length=1,
        max_length=100,
        pattern=r"(?i)^[a-z0-9][a-z0-9_.:/\-]*$",
    ),
]
InterfaceName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_./:\-]+$"
    ),
]
Protocol_ = Literal[
    "connected", "static", "local", "ospf", "bgp", "ibgp", "ebgp", "isis", "eigrp", "rip"
]


# Stripped on input: the existence guard and the call must see the same string.
BatfishName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
# An admin-configured Batfish source id (never a host or URL).
SourceId = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$")]


# D6-e: one short text per repeated field (sent 13-14 times with every Batfish tool). Where the
# names come from (list_batfish_networks, list_batfish_snapshots) is said once in BATFISH_PROMPT.
NETWORK_DESCRIPTION = "Batfish network name"
SNAPSHOT_DESCRIPTION = "Snapshot name; omit for the newest"
SOURCE_ID_DESCRIPTION = "Batfish source id; omit when there is only one"


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Target(_Input):
    """Which Batfish data to read. Names come from the discovery tools."""

    network: BatfishName = Field(description=NETWORK_DESCRIPTION)
    snapshot: BatfishName | None = Field(default=None, description=SNAPSHOT_DESCRIPTION)
    source_id: SourceId | None = Field(default=None, description=SOURCE_ID_DESCRIPTION)


class NetworksInput(_Input):
    source_id: SourceId | None = Field(default=None, description=SOURCE_ID_DESCRIPTION)


class SnapshotsInput(NetworksInput):
    network: BatfishName = Field(description=NETWORK_DESCRIPTION)


def _ip(value: str) -> str:
    return str(ipaddress.ip_address(value.strip()))


class RoutesInput(Target):
    nodes: list[NodeName] = Field(
        default_factory=list,
        max_length=MAX_NODES,
        description="Device names; empty means every device",
    )
    prefix: str | None = Field(
        default=None,
        max_length=50,
        description="IP or prefix, e.g. '10.1.2.3' or '10.1.0.0/16'; a bare address is a /32",
    )
    prefix_match_type: Literal[
        "exact", "longest_prefix_match", "longer_prefixes", "shorter_prefixes"
    ] = Field(
        default="longest_prefix_match",
        description="How prefix is matched; longest_prefix_match = 'which route does this IP use'",
    )
    protocols: list[Protocol_] = Field(
        default_factory=list, max_length=10, description="Only these routing protocols"
    )
    vrf: VrfName | None = Field(default=None, description="Only this VRF")

    @field_validator("prefix")
    @classmethod
    def _valid_prefix(cls, value: str | None) -> str | None:
        return None if value is None else str(ipaddress.ip_network(value.strip(), strict=False))


class BgpInput(Target):
    nodes: list[NodeName] = Field(
        default_factory=list,
        max_length=MAX_NODES,
        description="Device names; empty means every device",
    )
    only_problems: bool = Field(default=False, description="Hide sessions that are ESTABLISHED")


class InterfacesInput(Target):
    nodes: list[NodeName] = Field(
        default_factory=list,
        max_length=MAX_NODES,
        description="Device names; empty means every device",
    )
    interface: InterfaceName | None = Field(
        default=None,
        description="Interface name as the snapshot lists it: the long form, never 'Gi0/1' or "
        "'Po51' (e.g. 'GigabitEthernet0/1'; a port channel is 'Port-Channel51' or "
        "'Port-channel51': copy the capitals get_interface_properties shows). If unsure, leave "
        "it out and read the names from the nodes' interface list",
    )
    status: InterfaceStatus = Field(
        default="all",
        description=(
            "Only interfaces in this state: active, inactive, admin_down (shut down), or "
            "inactive_but_admin_up (configured up, yet Batfish treats it as inactive, usually a "
            "missing dependency such as a parent interface or port-channel member)"
        ),
    )


FilterName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=100,
        # Must not start with "/" (a regex specifier in Batfish) and has no comma or space.
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/\-]*$",
    ),
]


class FlowInput(Target):
    """The flow fields the ACL and reachability tools share."""

    dst_ip: str = Field(max_length=45, description="Destination IP address, e.g. '10.1.2.3'")
    src_ip: str | None = Field(
        default=None, max_length=45, description="Source IP address; optional"
    )
    ip_protocol: Literal["tcp", "udp", "icmp"] | None = Field(
        default=None, description="Protocol; optional"
    )
    dst_port: int | None = Field(
        default=None, ge=1, le=65535, description="Destination port; needs tcp or udp"
    )

    @field_validator("dst_ip", "src_ip")
    @classmethod
    def _valid_ip(cls, value: str | None) -> str | None:
        return None if value is None else _ip(value)

    @model_validator(mode="after")
    def _port_needs_a_port_protocol(self) -> FlowInput:
        if self.dst_port is not None and self.ip_protocol not in ("tcp", "udp"):
            raise ValueError("dst_port needs ip_protocol tcp or udp")
        return self


class TracerouteInput(FlowInput):
    node: NodeName = Field(description="Device the packet starts on")
    max_traces: int = Field(
        default=DEFAULT_TRACES, ge=1, le=MAX_TRACES, description="Paths to simulate at most"
    )
    trace_format: Literal["summary", "structured"] = Field(
        default="summary",
        description="summary groups identical paths with a count; structured returns raw traces",
    )


class AclInput(FlowInput):
    node: NodeName = Field(description="Device that holds the filter")
    filter_name: FilterName = Field(
        description="Exact name of the access list / filter on that device"
    )


class ReachabilityInput(FlowInput):
    node: NodeName = Field(description="Device the packet starts on")
    end_node: NodeName | None = Field(default=None, description="Device it should reach; optional")
    ignore_filters: bool = Field(
        default=False,
        description="Ignore ACLs: compare with and without to see whether a filter is the cause",
    )
    max_traces: int = Field(
        default=DEFAULT_TRACES, ge=1, le=MAX_TRACES, description="Paths to return at most"
    )


ReferenceSnapshotName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
]
_REFERENCE_DESCRIPTION = (
    "The snapshot to compare against: the older state. 'snapshot' (omit for the newest) is the "
    "newer state. Name from list_batfish_snapshots; it must differ from 'snapshot'"
)


class CompareFiltersInput(Target):
    reference_snapshot: ReferenceSnapshotName = Field(description=_REFERENCE_DESCRIPTION)
    nodes: list[NodeName] = Field(
        default_factory=list,
        max_length=MAX_NODES,
        description="Device names; empty means every device",
    )
    filters: FilterName | None = Field(
        default=None, description="Exact filter / ACL name; omit for every filter"
    )


class DifferentialReachabilityInput(ReachabilityInput):
    reference_snapshot: ReferenceSnapshotName = Field(description=_REFERENCE_DESCRIPTION)
    # Unlike the other flow tools the destination is optional: "what changed from this device"
    # is a question about every destination, which the header space of the question covers.
    dst_ip: str | None = Field(  # pyright: ignore[reportIncompatibleVariableOverride]
        default=None,
        max_length=45,
        description="Destination IP address; omit to look at every destination",
    )


class FactsInput(Target):
    nodes: list[NodeName] = Field(
        default_factory=list,
        max_length=MAX_NODES,
        description="Device names; empty means every device",
    )
    facts: list[FactKey] = Field(
        default_factory=lambda: list(DEFAULT_FACT_KEYS),
        min_length=1,
        max_length=len(get_args(FactKey)),
        description=(
            "Which facts to return. Default: Hostname, Logging_Servers (syslog), NTP_Servers, "
            "DNS_Servers, TACACS_Servers, SNMP_Trap_Servers"
        ),
    )


class DevicesInput(Target):
    nodes: list[NodeName] = Field(
        default_factory=list,
        max_length=MAX_NODES,
        description="Only these devices (full name or hostname); empty means every device",
    )
    include_ips: bool = Field(
        default=True, description="Also count each device's IP addresses and show a sample"
    )


class IpOwnersInput(Target):
    nodes: list[NodeName] = Field(
        default_factory=list,
        max_length=MAX_NODES,
        description="Only addresses owned by these devices; empty means every device",
    )
    ip: str | None = Field(
        default=None,
        max_length=64,
        description="One address ('10.0.0.1') or a prefix ('10.0.0.0/24'): who owns it",
    )
    duplicates_only: bool = Field(
        default=False, description="Only addresses that more than one interface owns"
    )

    @field_validator("ip")
    @classmethod
    def _check_ip(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        # Parsed, never passed on as typed: no specifier syntax reaches Batfish.
        return (
            str(ipaddress.ip_address(text))
            if "/" not in text
            else str(ipaddress.ip_network(text, strict=False))
        )


class ParseIssuesInput(Target):
    section: ParseSection = Field(
        default="all",
        description=(
            "files = config files that did not parse cleanly, warnings = lines the parser did "
            "not understand, issues = problems found while building the model; all = the three"
        ),
    )
    include_passed: bool = Field(
        default=False, description="Also list the files that parsed without a problem"
    )

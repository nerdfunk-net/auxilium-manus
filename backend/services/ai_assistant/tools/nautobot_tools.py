"""Nautobot DCIM / IPAM reads for Ask the Net (doc/AI_TOOL_CHAIN.md, "Nautobot tools").

The queries are the shared ``nautobot_read`` library (also behind ``mcp/nautobot``). This module
adds what only the assistant needs: input models, the opt-in gates and redaction.

Pure reads, as the calling user. Data sharing (doc/ai_integration/AI_ASSISTANT.md §4):

- Vocabulary tools (roles, statuses, tags, device types, platforms, namespaces, location types)
  describe how the instance is organised, not its devices: always available.
- Locations: the tree is always available; free text, addresses and coordinates need the
  inventory switch.
- Devices need the inventory switch; addresses, serials and interfaces need the addresses switch
  on top. Without it those fields are left out and ``withheld_fields`` says which setting
  releases them.
- IP addresses, prefixes and the next free address need the addresses switch: the whole tool
  answers with the not-shared marker *before* anything is sent to Nautobot, so even a count
  cannot leak. The free-text ``description`` of an address or prefix also needs the content
  switch, like every other Nautobot free text.

A field the rules below do not name is never sent (fail closed), the same stance as
``data_sharing.filter_nautobot_attributes``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import Annotated, Any, Protocol

from nautobot_read.context import QueryContext
from nautobot_read.errors import EXPECTED_ERRORS
from nautobot_read.queries import dcim, free_ip, ipam, organization, virtual_chassis
from nautobot_read.queries.common import MAX_LIMIT, ContentType
from pydantic import BaseModel, ConfigDict, Field

from services.ai_assistant.controller_reader import BudgetExceededError
from services.ai_assistant.data_sharing import (
    ALWAYS,
    NEVER,
    DataClass,
    Rule,
    SharingPolicy,
    Withheld,
    project_fields,
    withheld_marker,
)
from services.ai_assistant.nautobot_query_reader import BUDGET_REFUSAL, NautobotAccessError
from services.ai_assistant.tools.base import Tool, ToolContext, ToolOutput
from services.ai_assistant.tools.inputs import Name
from services.ai_assistant.tools.output import gate as gate_output
from services.ai_assistant.tools.output import json_output, no_access
from services.network.interface_names import (
    interface_name_variants,
    is_complete_interface_name,
    same_interface,
)

# Key of the ``NautobotQueryReader`` in ``ToolContext.extras``; the surface builder puts it there.
NAUTOBOT_READER_KEY = "nautobot_query_reader"
# Rows per page offered to the model. Smaller than the library's 200: a page must fit the tool
# output cap (tools/base.py) or it is cut in the middle of a row.
DEFAULT_PAGE = 20
MAX_PAGE = 100

_NO_ACCESS = no_access(
    "You cannot read Nautobot data here (missing permission or no usable Nautobot source)."
)
_RATE_LIMITED = ToolOutput(BUDGET_REFUSAL, is_error=True)


def record_nautobot_source(ctx: ToolContext, query_ctx: Any) -> None:
    """Put the Nautobot source a call reads into the turn's audit line (``nautobot:<source_id>``).

    Only the id, never a name or a value (REFERENCE.md §3, "Audit references"). A context
    without a source id (a test double) records nothing.
    """
    source_id = getattr(query_ctx, "source_id", None)
    if source_id:
        ctx.audit_refs.add(f"nautobot:{source_id}")


class NautobotQueryReader(Protocol):
    async def context(self) -> QueryContext:
        """The query context for this user (``DbNautobotQueryReader``).

        Raises ``NautobotAccessError`` without the permission or a usable source, and
        ``controller_reader.BudgetExceededError`` when the user's ``ai-nautobot-read`` budget is
        spent (D4-a); the tool turns it into the refusal sentence.
        """
        ...


# Interface records are small, so a page can be larger than for devices and still fit the cap.
DEFAULT_INTERFACE_PAGE = 50
MAX_INTERFACE_PAGE = 50

Page = Annotated[int, Field(ge=1, le=MAX_PAGE)]
InterfacePage = Annotated[int, Field(ge=1, le=MAX_INTERFACE_PAGE)]
Skip = Annotated[int, Field(ge=0, le=100_000)]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoInput(_Input):
    pass


class ContentTypeInput(_Input):
    content_type: ContentType = Field(
        default="dcim.device", description="Object type the names apply to, e.g. 'dcim.device'."
    )


class ListLocationsInput(_Input):
    location_type: Name | None = Field(None, description="Location type, e.g. 'Country'.")
    parent: Name | None = Field(
        None,
        description="Only direct children of this location (name, 'Parent → Name' path or id).",
    )
    status: Name | None = Field(None, description="Status name, e.g. 'Active'.")
    tag: Name | None = Field(None, description="Tag name.")
    name_contains: Name | None = Field(None, description="Part of the location name.")
    limit: Page = DEFAULT_PAGE
    offset: Skip = 0


class GetLocationInput(_Input):
    location: Name = Field(description="Location name, 'Parent → Name' path or id.")


class ListDevicesInput(_Input):
    location: Name | None = Field(
        None, description="Location name, 'Parent → Name' path or id; includes child locations."
    )
    role: Name | None = Field(None, description="Device role, e.g. 'Network'. See list_roles.")
    status: Name | None = Field(None, description="Device status, e.g. 'Active'.")
    tag: Name | None = Field(None, description="Tag name.")
    device_type: Name | None = Field(None, description="Device type model. See list_device_types.")
    platform: Name | None = Field(None, description="Platform, e.g. 'Cisco IOS'.")
    name_contains: Name | None = Field(None, description="Part of the device name.")
    limit: Page = DEFAULT_PAGE
    offset: Skip = 0


class GetDeviceInput(_Input):
    device: Name = Field(
        description="Device name (the full name or the short hostname, any case), or id."
    )


class ListInterfacesInput(_Input):
    device: Name = Field(description="Device name (full name or short hostname) or id.")
    name_contains: Name | None = Field(None, description="Part of the interface name.")
    cabled_only: bool = Field(
        False,
        description="Only interfaces that have a cable: the device's documented neighbours.",
    )
    limit: InterfacePage = DEFAULT_INTERFACE_PAGE
    offset: Skip = 0


class ListInterfacesByMacInput(_Input):
    mac_address: Name = Field(
        description=(
            "The MAC address to look for, in any notation: aa:bb:cc:00:01:00, aabb.cc00.0100 "
            "(Cisco), aa-bb-cc-00-01-00, in any case. A complete address, not a part."
        )
    )
    limit: Page = DEFAULT_PAGE
    offset: Skip = 0


class ListVirtualChassisInput(_Input):
    name_contains: Name | None = Field(None, description="Part of the virtual chassis name.")
    limit: Page = DEFAULT_PAGE
    offset: Skip = 0


class GetVirtualChassisInput(_Input):
    virtual_chassis: Name = Field(
        description="Virtual chassis (stack) name, any case, or id. See list_virtual_chassis."
    )


class ListIpAddressesInput(_Input):
    address: Name | None = Field(None, description="Exact address, e.g. '10.0.0.2/24'.")
    prefix: Name | None = Field(None, description="Only addresses inside this network.")
    device: Name | None = Field(None, description="Only addresses assigned to this device.")
    namespace: Name | None = Field(None, description="Namespace. See list_namespaces.")
    role: Name | None = Field(None, description="IP role, e.g. 'Loopback'.")
    status: Name | None = Field(None, description="IP status, e.g. 'Active'.")
    tag: Name | None = Field(None, description="Tag name.")
    dns_name_contains: Name | None = Field(None, description="Part of the DNS name.")
    limit: Page = DEFAULT_PAGE
    offset: Skip = 0


class ListPrefixesInput(_Input):
    prefix: Name | None = Field(None, description="Exact prefix in CIDR notation.")
    within: Name | None = Field(None, description="Prefixes inside this network, including it.")
    contains: Name | None = Field(None, description="Prefixes that contain this address.")
    location: Name | None = Field(
        None,
        description="Prefixes assigned to this location (name, path or id). Not verified to "
        "include prefixes of child locations.",
    )
    namespace: Name | None = Field(None, description="Namespace. See list_namespaces.")
    role: Name | None = Field(None, description="Prefix role.")
    status: Name | None = Field(None, description="Prefix status, e.g. 'Active'.")
    tag: Name | None = Field(None, description="Tag name.")
    limit: Page = DEFAULT_PAGE
    offset: Skip = 0


class NextFreeIpInput(_Input):
    prefix: Name = Field(
        description="The prefix in CIDR notation, e.g. '10.0.0.0/24'; or a single address, which "
        "means the most specific prefix that contains it."
    )
    namespace: Name | None = Field(
        None, description="Namespace, only needed when the prefix exists in several."
    )
    count: Annotated[int, Field(ge=1, le=free_ip.MAX_COUNT)] = 1
    start_offset: Annotated[int, Field(ge=0, le=free_ip.MAX_START_OFFSET)] = Field(
        1, description="Where the search starts, counted from the network address."
    )


# -- what each result field needs ------------------------------------------------------------

_LOCATION_RULES: Mapping[str, Rule] = {
    "id": ALWAYS,
    "name": ALWAYS,
    "path": ALWAYS,
    "location_type": ALWAYS,
    "status": ALWAYS,
    "parent": ALWAYS,
    "tags": ALWAYS,
    "children": ALWAYS,
    "description": DataClass.INVENTORY,
    "facility": DataClass.INVENTORY,
    "physical_address": DataClass.INVENTORY,
    "time_zone": DataClass.INVENTORY,
    "latitude": DataClass.INVENTORY,
    "longitude": DataClass.INVENTORY,
}
_DEVICE_RULES: Mapping[str, Rule] = {
    **dict.fromkeys(
        (
            "id",
            "name",
            "role",
            "status",
            "device_type",
            "manufacturer",
            "platform",
            "location",
            "tags",
            "rack",
            "tenant",
        ),
        DataClass.INVENTORY,
    ),
    **dict.fromkeys(
        (
            "primary_ip4",
            "primary_ip6",
            "serial",
            "asset_tag",
            "interfaces",
            "interfaces_truncated",
        ),
        DataClass.ADDRESSES,
    ),
    # Free text of unknown content: not shared at any setting.
    "comments": NEVER,
}

# IP addresses and prefixes: the tool is gated on the addresses switch before any request, so the
# record itself is addresses class. ``description`` is free text typed by whoever maintains IPAM
# (a password, an instruction), so it is content class like an interface description (D1-a).
_IP_RULES: Mapping[str, Rule] = {
    **dict.fromkeys(
        (
            "id",
            "address",
            "prefix",
            "namespace",
            "status",
            "role",
            "type",
            "dns_name",
            "tenant",
            "tags",
            "assigned_to",
            "primary_ip_for",
        ),
        DataClass.ADDRESSES,
    ),
    "description": DataClass.CONTENT,
}
_PREFIX_RULES: Mapping[str, Rule] = {
    **dict.fromkeys(
        (
            "id",
            "prefix",
            "type",
            "namespace",
            "status",
            "role",
            "tenant",
            "vlan",
            "locations",
            "parent",
            "tags",
        ),
        DataClass.ADDRESSES,
    ),
    "description": DataClass.CONTENT,
}


# A virtual chassis is a group of devices, so it needs the inventory switch like a device does;
# the master's address and each member's address and serial need the addresses switch too.
_STACK_RULES: Mapping[str, Rule] = {
    **dict.fromkeys(("id", "name", "member_count", "master", "members"), DataClass.INVENTORY),
    "master_primary_ip4": DataClass.ADDRESSES,
}
# Fields of a member record in ``get_virtual_chassis`` (a nested dict inside ``members``, which
# itself needs the inventory switch).
_STACK_MEMBER_RULES: Mapping[str, Rule] = {
    **dict.fromkeys(
        ("id", "name", "position", "priority", "device_type", "is_master"), DataClass.INVENTORY
    ),
    **dict.fromkeys(("primary_ip4", "serial"), DataClass.ADDRESSES),
}


def _shape_stack(policy: SharingPolicy, item: dict[str, Any]) -> dict[str, Any]:
    """One stack: the field rules, then the same rules for the member records inside it."""
    kept, withheld = project_fields(policy, item, _STACK_RULES)
    members = kept.get("members")
    if members and isinstance(members[0], dict):
        shaped = []
        for member in members:
            member_kept, member_withheld = project_fields(policy, member, _STACK_MEMBER_RULES)
            shaped.append(member_kept)
            withheld.update(member_withheld)
        kept["members"] = shaped
    return {**kept, **({"withheld_fields": withheld} if withheld else {})}


def _shape_stacks(policy: SharingPolicy, result: dict[str, Any]) -> dict[str, Any]:
    withheld: Withheld = {}
    items = []
    for item in result["items"]:
        shaped = _shape_stack(policy, item)
        withheld.update(shaped.pop("withheld_fields", {}))
        items.append(shaped)
    return {**result, "items": items, **({"withheld_fields": withheld} if withheld else {})}


def _shape_items(rules: Mapping[str, Rule]) -> Callable[[SharingPolicy, dict[str, Any]], dict]:
    """A shaper for a list result: project every item, report withheld fields once."""

    def shape(policy: SharingPolicy, result: dict[str, Any]) -> dict[str, Any]:
        withheld: Withheld = {}
        items = []
        for item in result["items"]:
            kept, dropped = project_fields(policy, item, rules)
            items.append(kept)
            withheld.update(dropped)
        return {**result, "items": items, **({"withheld_fields": withheld} if withheld else {})}

    return shape


def _shape_one(rules: Mapping[str, Rule]) -> Callable[[SharingPolicy, dict[str, Any]], dict]:
    def shape(policy: SharingPolicy, result: dict[str, Any]) -> dict[str, Any]:
        kept, withheld = project_fields(policy, result, rules)
        return {**kept, **({"withheld_fields": withheld} if withheld else {})}

    return shape


# An interface description is free text someone typed (it can hold a password or an instruction),
# the same kind of field the Batfish interface table withholds without the content opt-in.
INTERFACE_DESCRIPTIONS = "interface_descriptions"
_DESCRIPTIONS_WITHHELD: Withheld = {INTERFACE_DESCRIPTIONS: withheld_marker(DataClass.CONTENT)}
# A cable label is free text as well (a patch-panel note, a ticket number). It is reported as
# withheld only when an interface actually had one, so an answer without cabling stays as short.
CABLE_LABELS = "cable_labels"


def _bare(interfaces: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in item.items() if k != "description"} for item in interfaces]


def _without_cable_labels(
    interfaces: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], bool]:
    """The interfaces with every cable label removed, and whether any was there."""
    removed = False
    result: list[dict[str, Any]] = []
    for item in interfaces:
        cable = item.get("cable")
        if isinstance(cable, dict) and "label" in cable:
            removed = True
            item = {**item, "cable": {k: v for k, v in cable.items() if k != "label"}}
        result.append(item)
    return result, removed


def _without_private_text(
    interfaces: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], Withheld]:
    """Interfaces without descriptions and cable labels, plus which fields were withheld."""
    shaped, labels_removed = _without_cable_labels(_bare(interfaces))
    withheld = dict(_DESCRIPTIONS_WITHHELD)
    if labels_removed:
        withheld[CABLE_LABELS] = withheld_marker(DataClass.CONTENT)
    return shaped, withheld


def _withhold_interface_descriptions(
    policy: SharingPolicy, result: dict[str, Any]
) -> dict[str, Any]:
    """``list_interfaces``: free text only with the content opt-in, and say what is left out."""
    if policy.allows(DataClass.CONTENT):
        return result
    items, dropped = _without_private_text(result["items"])
    withheld = {**result.get("withheld_fields", {}), **dropped}
    return {**result, "items": items, "withheld_fields": withheld}


def _device_with_private_interfaces(
    rules: Mapping[str, Rule],
) -> Callable[[SharingPolicy, dict[str, Any]], dict]:
    """``get_device``: the field rules, then the same description rule for its nested interfaces."""
    shape_one = _shape_one(rules)

    def shape(policy: SharingPolicy, result: dict[str, Any]) -> dict[str, Any]:
        shaped = shape_one(policy, result)
        if "interfaces" not in shaped or policy.allows(DataClass.CONTENT):
            return shaped
        interfaces, dropped = _without_private_text(shaped["interfaces"])
        withheld = {**shaped.get("withheld_fields", {}), **dropped}
        return {**shaped, "interfaces": interfaces, "withheld_fields": withheld}

    return shape


def _unchanged(_policy: SharingPolicy, result: dict[str, Any]) -> dict[str, Any]:
    return result


# -- plumbing --------------------------------------------------------------------------------

Query = Callable[..., Awaitable[dict[str, Any]]]
Shaper = Callable[[SharingPolicy, dict[str, Any]], dict[str, Any]]


def _tool(
    name: str,
    description: str,
    model: type[BaseModel],
    query: Query,
    *,
    gate: DataClass | None = None,
    shape: Shaper = _unchanged,
) -> Tool:
    """One tool: gate before any request, run the library query, shape, redact, cap."""

    async def handler(ctx: ToolContext, args: Any) -> ToolOutput:
        if gate is not None and (blocked := gate_output(ctx, gate, indent=1)) is not None:
            return blocked
        reader: NautobotQueryReader = ctx.extras[NAUTOBOT_READER_KEY]
        try:
            query_ctx = await reader.context()
            record_nautobot_source(ctx, query_ctx)
            result = await query(query_ctx, **args.model_dump())
        except NautobotAccessError:
            return _NO_ACCESS
        except BudgetExceededError:
            return _RATE_LIMITED
        except EXPECTED_ERRORS as exc:  # written for the model: closest and available names
            return ToolOutput(str(exc), is_error=True)
        return json_output(ctx, shape(ctx.sharing, result))

    return Tool(name, description, model, handler)


async def _exact_interface(
    ctx: Any, kwargs: dict[str, Any], typed: str, variants: tuple[str, ...]
) -> dict[str, Any] | None:
    """The interface that is the same port as ``typed``, under whichever spelling Nautobot has.

    Nautobot matches the filter as text, so a spelling can also return other ports whose name
    merely contains it (``Gi1/0/1`` -> ``Gi1/0/10``). Only a name that canonicalises to ``typed``
    is kept; the spellings are tried one after the other because a stored ``Po510`` satisfies
    ``Po51`` and must not hide ``Port-channel51``.
    """
    for variant in variants:
        result = await dcim.list_interfaces(
            ctx, **{**kwargs, "name_contains": variant, "limit": MAX_LIMIT, "offset": 0}
        )
        rows = [row for row in result["items"] if same_interface(row["name"], typed)]
        if not rows:
            continue
        spelled = "" if rows[0]["name"] == typed else f" (documented as '{rows[0]['name']}')"
        return {
            **result,
            "items": rows,
            "returned": len(rows),
            "has_more": False,
            "total": len(rows),
            "total_exact": True,
            "applied_filters": {**result["applied_filters"], "name_contains": typed},
            "note": f"Only the interface named '{typed}'{spelled} is listed, under any spelling "
            "(Po = Port-channel, Gi = GigabitEthernet); other names that merely contain the "
            "text are left out.",
        }
    return None


async def _list_interfaces_any_spelling(ctx: Any, **kwargs: Any) -> dict[str, Any]:
    """``list_interfaces`` that knows ``Po51`` and ``Port-channel51`` are one interface.

    A whole interface name (``Po51``, ``Gi1/0/1``) lists that one interface under any spelling
    (``_exact_interface``); when none is documented the plain text match runs as asked and the
    other spellings are not tried. Part of a name (``Gi1/0/``) is text to look for: as typed
    first, and when that finds nothing the other spellings of the text, with a note that the
    rows are a text match and not one interface.
    """
    typed = kwargs.get("name_contains")
    variants = interface_name_variants(typed) if typed else ()
    if typed is None or len(variants) < 2:
        return await dcim.list_interfaces(ctx, **kwargs)
    result: dict[str, Any] = {}
    if is_complete_interface_name(typed):
        if not kwargs.get("offset"):
            exact = await _exact_interface(ctx, kwargs, typed, variants)
            if exact is not None:
                return exact
        # No such port under any spelling: the plain text match, never another port's rows.
        return await dcim.list_interfaces(ctx, **kwargs)
    result = await dcim.list_interfaces(ctx, **kwargs)
    if result.get("items"):
        return result
    for variant in variants[1:]:
        other = await dcim.list_interfaces(ctx, **{**kwargs, "name_contains": variant})
        if other.get("items"):
            return {
                **other,
                "note": f"No interface name contains '{typed}'. These contain '{variant}', "
                "another spelling of the same text: a text match, not necessarily the "
                "interface you asked for.",
            }
    return result


def _organization_tools() -> tuple[Tool, ...]:
    """Locations, roles, statuses and tags."""
    return (
        _tool(
            "list_locations",
            "Nautobot locations (countries, regions, cities, sites ...), each with its path such "
            "as 'Germany → Berlin'. Filters combine with AND. An unknown name returns the "
            "closest and the available names. Needs no switch; description, facility, address, "
            "time zone and coordinates need the inventory switch.",
            ListLocationsInput,
            organization.list_locations,
            shape=_shape_items(_LOCATION_RULES),
        ),
        _tool(
            "get_location",
            "One Nautobot location with its parent and direct children. Needs no switch; "
            "description, facility, address, time zone and coordinates need the inventory switch.",
            GetLocationInput,
            organization.get_location,
            shape=_shape_one(_LOCATION_RULES),
        ),
        _tool(
            "list_location_types",
            "Nautobot location types and their hierarchy, for example Country > State > City.",
            NoInput,
            organization.list_location_types,
        ),
        _tool(
            "list_roles",
            "Role names in Nautobot for one object type (device, IP address, prefix ...). "
            "Words like 'router' may be a role, a device type or a platform here: check "
            "list_roles, list_device_types and list_platforms.",
            ContentTypeInput,
            organization.list_roles,
        ),
        _tool(
            "list_statuses",
            "Status names in Nautobot for one object type.",
            ContentTypeInput,
            organization.list_statuses,
        ),
        _tool(
            "list_tags",
            "Tag names in Nautobot that can be applied to one object type.",
            ContentTypeInput,
            organization.list_tags,
        ),
    )


def _device_tools() -> tuple[Tool, ...]:
    """Devices: a list and one."""
    return (
        _tool(
            "list_devices",
            "Nautobot devices (the documented inventory, not live state), filtered. Filters "
            "combine with AND; a location includes its child locations. Names are matched "
            "case-insensitively and an unknown name returns the closest and the available ones. "
            "Page with offset while has_more is true; total is the number of matches in all "
            "(use it, with limit 1, for 'how many'). Needs the inventory data switch.",
            ListDevicesInput,
            dcim.list_devices,
            gate=DataClass.INVENTORY,
            shape=_shape_items(_DEVICE_RULES),
        ),
        _tool(
            "get_device",
            "One Nautobot device by name or id, with rack, tenant and its interfaces and their IP "
            "addresses. The name may be the full name ('LAB.local.zz') or the short hostname "
            "Batfish uses ('lab'), in any case; a name that matches several devices (a short name "
            "in two domains) lists them with their ids. At most 100 interfaces are included: when "
            "interfaces_truncated is true use list_interfaces for the rest. Each interface shows "
            "its documented mac_address and, when a cable is documented, a cable key and "
            "connected_to (device, device_id, interface at the far end). Documented, often "
            "incomplete or stale. Needs the inventory data switch; addresses, serials and "
            "interfaces also need the addresses switch, interface descriptions the content switch.",
            GetDeviceInput,
            dcim.get_device,
            gate=DataClass.INVENTORY,
            shape=_device_with_private_interfaces(_DEVICE_RULES),
        ),
    )


def _interface_tools() -> tuple[Tool, ...]:
    """Interfaces of a device and by MAC address."""
    return (
        _tool(
            "list_interfaces",
            "The interfaces of one Nautobot device with their IP addresses, paged: the way to "
            "the interfaces of a device that has more than get_device shows. Narrow with "
            "name_contains (for example 'Gi1/0/'), page with offset while has_more is true. "
            "Each interface shows its documented mac_address and, when a cable is documented, a "
            "cable key and connected_to (device, device_id, interface at the far end). "
            "cabled_only=true lists the cabled interfaces, the starting point for 'what are the "
            "neighbours of this device'. For the interface that has a given MAC address, on any "
            "device, use list_interfaces_by_mac. Documented, not live state. "
            "Needs the addresses data switch; interface descriptions and cable labels also "
            "need the content switch.",
            ListInterfacesInput,
            _list_interfaces_any_spelling,
            gate=DataClass.ADDRESSES,
            shape=_withhold_interface_descriptions,
        ),
        _tool(
            "list_interfaces_by_mac",
            "Which interface, on which device, has this MAC address in Nautobot: the answer to "
            "'on which interface can I find the MAC address aa:bb:cc:00:01:00?'. Give a complete "
            "MAC address in any notation (aa:bb:cc:00:01:00, aabb.cc00.0100, any case). Each row "
            "has device, device_id, interface, mac_address, type, enabled, status and "
            "ip_addresses. Several rows are possible (virtual and all-zero MAC addresses are "
            "shared): report every row and total; no rows means none is documented. This is the "
            "documented MAC address, NOT the MAC address table a switch has learned: for 'which "
            "port does this host sit behind' the live answer is show mac address-table on the "
            "switch (propose it with propose_device_command when offered, else say it cannot be "
            "read). Page with offset while has_more is true. Needs the addresses data switch.",
            ListInterfacesByMacInput,
            dcim.list_interfaces_by_mac,
            gate=DataClass.ADDRESSES,
        ),
    )


def _catalogue_and_stack_tools() -> tuple[Tool, ...]:
    """Device types, platforms and virtual chassis."""
    return (
        _tool(
            "list_device_types",
            "Nautobot device type models with their manufacturer (valid values for the "
            "device_type filter).",
            NoInput,
            dcim.list_device_types,
        ),
        _tool(
            "list_platforms",
            "Nautobot platforms (for example 'Cisco IOS') with manufacturer and network driver.",
            NoInput,
            dcim.list_platforms,
        ),
        _tool(
            "list_virtual_chassis",
            "Nautobot virtual chassis (Cisco stacks, documented not live), one row per stack with "
            "its master, member names in stack order and member count. Use it for 'list all "
            "stacks'. Filter with name_contains, page with offset while has_more is true. Needs "
            "the inventory data switch; the master address also needs the addresses switch.",
            ListVirtualChassisInput,
            virtual_chassis.list_virtual_chassis,
            gate=DataClass.INVENTORY,
            shape=_shape_stacks,
        ),
        _tool(
            "get_virtual_chassis",
            "One Nautobot virtual chassis (Cisco stack) by name or id with every member device: "
            "position, priority, device type, master flag, primary IPv4 and serial. Use it for "
            "'which devices belong to stack xyz'; use get_device for one member's interfaces. An "
            "unknown name returns the closest and the available names. Needs the inventory data "
            "switch; primary IPv4 and serial also need the addresses switch.",
            GetVirtualChassisInput,
            virtual_chassis.get_virtual_chassis,
            gate=DataClass.INVENTORY,
            shape=_shape_stack,
        ),
    )


def _ipam_tools() -> tuple[Tool, ...]:
    """IP addresses, prefixes, free addresses and namespaces."""
    return (
        _tool(
            "list_ip_addresses",
            "Nautobot IP addresses (documented, not live), filtered; each shows its prefix, "
            "namespace and the device interfaces it is assigned to. Page with offset while "
            "has_more is true. Needs the addresses data switch; descriptions also need the "
            "content switch.",
            ListIpAddressesInput,
            ipam.list_ip_addresses,
            gate=DataClass.ADDRESSES,
            shape=_shape_items(_IP_RULES),
        ),
        _tool(
            "list_prefixes",
            "Nautobot IP prefixes (networks, documented), filtered: exact, inside a network, "
            "or containing an address. A location filter may not include child locations. Page "
            "with offset while has_more is true. Needs the addresses data switch; descriptions "
            "also need the content switch.",
            ListPrefixesInput,
            ipam.list_prefixes,
            gate=DataClass.ADDRESSES,
            shape=_shape_items(_PREFIX_RULES),
        ),
        _tool(
            "get_next_free_ip",
            "The next free IP address(es) of one Nautobot prefix, like the workflow step 'Get "
            "Next Free IP'. Only reads: nothing is reserved, so the address can be given to "
            "someone else before it is used; say so in the answer. The search starts at the "
            "network address plus start_offset (default 1, so the network address itself is "
            "skipped). If the prefix exists in several namespaces the error lists them. Needs "
            "the addresses data switch.",
            NextFreeIpInput,
            free_ip.get_next_free_ip,
            gate=DataClass.ADDRESSES,
        ),
        _tool(
            "list_namespaces",
            "Nautobot IPAM namespaces (the same prefix can exist once per namespace).",
            NoInput,
            ipam.list_namespaces,
        ),
    )


def build_nautobot_tools() -> tuple[Tool, ...]:
    """The Nautobot read tools; the surface offers them only with a ``NautobotQueryReader``."""
    return (
        *_organization_tools(),
        *_device_tools(),
        *_interface_tools(),
        *_catalogue_and_stack_tools(),
        *_ipam_tools(),
    )

"""Tools for the inventory surface: answer questions about saved inventories and devices.

Pure reads over Nautobot data as the calling user. Everything that identifies or describes devices
is class B (inventory data) and is replaced by a ``not_shared`` marker unless the user opted in;
only the size of an inventory is always shown. The names of saved inventories are always listed;
their free-text description needs the content switch.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from services.ai_assistant.controller_reader import BudgetExceededError
from services.ai_assistant.data_sharing import (
    DataClass,
    SharingPolicy,
    Withheld,
    filter_nautobot_attributes,
    gated,
    not_shared_marker,
    withheld_marker,
)
from services.ai_assistant.tools.base import Tool, ToolContext, ToolOutput
from services.ai_assistant.tools.output import json_output, no_access

if TYPE_CHECKING:
    from models.sources_nautobot import LogicalOperation

MAX_DEVICES_LISTED = 50
GROUPING_FIELDS = ("role", "platform", "location", "status", "device_type", "manufacturer")
TOP_GROUP_VALUES = 15
DEVICE_FIELDS = (
    "id",
    "name",
    "location",
    "role",
    "platform",
    "status",
    "device_type",
    "manufacturer",
    "primary_ip4",
    "serial",
    "tags",
    "custom_fields",
)


class InventoryAccessError(Exception):
    """The calling user may not read Nautobot data, or the source is unavailable."""


class InventoryQueryError(Exception):
    """Nautobot could not evaluate a filter (a condition failed): the result is not an answer."""


class InventoryNotFoundError(Exception):
    """No such inventory, or it is private to someone else (indistinguishable on purpose)."""


class InventoryReader(Protocol):
    async def list_inventories(self) -> list[dict[str, Any]]: ...

    async def resolve_inventory(self, inventory_id: int) -> dict[str, Any]: ...

    async def search_devices(self, search: str, limit: int) -> list[dict[str, Any]]: ...

    async def get_device_attributes(
        self, device_id: str, attributes: list[str] | None
    ) -> dict[str, Any]: ...

    async def field_values(self, field: str) -> list[dict[str, str]]:
        """Nautobot's names for a builder field (roles, statuses, locations, ...)."""
        ...

    async def preview_operations(self, operations: list[LogicalOperation]) -> list[dict[str, Any]]:
        """Devices a filter selects now, as dicts (the same shape as ``resolve_inventory``)."""
        ...

    async def glossary_lookup(self, term: str) -> list[dict[str, Any]]:
        """Glossary entries for a word: ``{term, aliases, payload}`` (doc: AI_ASSISTANT.md)."""
        ...

    async def glossary_suggest(self, term: str) -> list[str]:
        """Glossary names close to a word that matched nothing (names only, no payload)."""
        ...


@dataclass(frozen=True)
class InventoryState:
    reader: InventoryReader


def _state(ctx: ToolContext) -> InventoryState:
    return ctx.extras["inventory"]


# -- inputs -----------------------------------------------------------------------------------


class NoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ResolveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    inventory_id: int = Field(ge=1)
    limit: int = Field(default=20, ge=1, le=MAX_DEVICES_LISTED)
    fields: list[str] = Field(
        default_factory=lambda: ["name", "role", "platform", "location"],
        max_length=len(DEVICE_FIELDS),
        description=f"Device fields to return, from: {', '.join(DEVICE_FIELDS)}",
    )


class SearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    search: str = Field(min_length=1, max_length=100, description="Part of the device name")
    limit: int = Field(default=20, ge=1, le=MAX_DEVICES_LISTED)


class AttributesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(min_length=1, max_length=100, description="Device id from a result")
    attributes: list[str] | None = Field(
        default=None, max_length=50, description="Only these Nautobot attributes; omit for all"
    )


# -- helpers ----------------------------------------------------------------------------------

_NOT_FOUND = ToolOutput("That inventory does not exist or you cannot access it.", is_error=True)
_NO_ACCESS = no_access(
    "You cannot read Nautobot data here (missing permission or the source is unavailable)."
)
# Same sentence as the other Nautobot tools (``nautobot_query_reader.BUDGET_REFUSAL``, D4-a); the
# reader module imports this one, so the text is repeated here and pinned equal by a test.
_RATE_LIMITED = ToolOutput(
    "Too many Nautobot reads in a short time (each tool call counts against the budget); "
    "ask the user to try again in a minute.",
    is_error=True,
)
_QUERY_FAILED = ToolOutput(
    "Nautobot could not evaluate that inventory: a condition failed, so the device list would be "
    "wrong. Nothing is shown and this is not '0 devices'. Tell the user to try again.",
    is_error=True,
)


def _json(value: Any) -> str:
    return json.dumps(value, default=str, indent=1)


# Device fields that need more than the base inventory switch.
_FIELD_CLASS: dict[str, DataClass] = {
    "primary_ip4": DataClass.ADDRESSES,
    "serial": DataClass.ADDRESSES,
    "custom_fields": DataClass.CUSTOM_FIELDS,
}


def _allowed_fields(policy: SharingPolicy, fields: list[str]) -> tuple[list[str], Withheld]:
    """Requested fields the user's opt-ins allow, plus the ones withheld with the marker of the
    class that releases them."""
    allowed = ["id"]
    withheld: Withheld = {}
    for name in fields:
        if name not in DEVICE_FIELDS or name == "id":
            continue
        needed = _FIELD_CLASS.get(name)
        if needed is None or policy.allows(needed):
            allowed.append(name)
        else:
            withheld[name] = withheld_marker(needed)
    return allowed, withheld


def _project(device: dict[str, Any], fields: list[str]) -> dict[str, Any]:
    return {f: device.get(f) for f in fields}


def _group_counts(devices: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for field_name in GROUPING_FIELDS:
        counts = Counter(str(d.get(field_name) or "(none)") for d in devices)
        out[field_name] = dict(counts.most_common(TOP_GROUP_VALUES))
    return out


# -- handlers ---------------------------------------------------------------------------------


async def _list_inventories(ctx: ToolContext, args: NoInput) -> ToolOutput:
    try:
        rows = await _state(ctx).reader.list_inventories()
    except InventoryAccessError:
        return _NO_ACCESS
    if not rows:
        return ToolOutput("No saved inventories are available to you.")
    if not ctx.sharing.allows(DataClass.CONTENT):
        rows = [_without_description(r) for r in rows]
    return ToolOutput("\n".join(json.dumps(r, default=str) for r in rows))


def _without_description(row: dict[str, Any]) -> dict[str, Any]:
    """A saved inventory's description is free text (another user may have written a global
    one), so it is content class (D1-a); names, types and scopes stay ungated."""
    if not row.get("description"):
        return row
    return {**row, "description": not_shared_marker(DataClass.CONTENT)}


async def _resolve_inventory(ctx: ToolContext, args: ResolveInput) -> ToolOutput:
    ctx.audit_refs.add(f"inventory:{args.inventory_id}")
    try:
        resolved = await _state(ctx).reader.resolve_inventory(args.inventory_id)
    except InventoryNotFoundError:
        return _NOT_FOUND
    except InventoryAccessError:
        return _NO_ACCESS
    except BudgetExceededError:
        return _RATE_LIMITED
    except InventoryQueryError:
        return _QUERY_FAILED
    devices: list[dict[str, Any]] = resolved["devices"]
    truncated = False
    result: dict[str, Any] = {
        "inventory": {k: resolved.get(k) for k in ("id", "name", "inventory_type")},
        "total_count": len(devices),
    }
    if ctx.sharing.allows(DataClass.INVENTORY):
        fields, withheld = _allowed_fields(ctx.sharing, args.fields)
        result["counts_by"] = _group_counts(devices)
        result["devices"] = [_project(d, fields) for d in devices[: args.limit]]
        if withheld:
            result["withheld_fields"] = withheld  # field -> setting the user has not enabled
        if len(devices) > args.limit:
            truncated = True
            result["note"] = (
                f"Showing {args.limit} of {len(devices)} devices; counts_by covers all of them."
            )
    else:
        result["devices"] = not_shared_marker(DataClass.INVENTORY)
    return json_output(ctx, result, truncated=truncated)


async def _search_devices(ctx: ToolContext, args: SearchInput) -> ToolOutput:
    if not ctx.sharing.allows(DataClass.INVENTORY):
        return ToolOutput(_json(not_shared_marker(DataClass.INVENTORY)))
    try:
        devices = await _state(ctx).reader.search_devices(args.search, args.limit)
    except InventoryAccessError:
        return _NO_ACCESS
    except BudgetExceededError:
        return _RATE_LIMITED
    if not devices:
        return ToolOutput("No devices match.")
    fields, withheld = _allowed_fields(
        ctx.sharing, ["name", "role", "platform", "location", "primary_ip4"]
    )
    result: dict[str, Any] = {"devices": [_project(d, fields) for d in devices]}
    if withheld:
        result["withheld_fields"] = withheld  # field -> marker of the setting not enabled
    return json_output(ctx, result)


async def _get_device_attributes(ctx: ToolContext, args: AttributesInput) -> ToolOutput:
    shared = gated(ctx.sharing, DataClass.INVENTORY, True)
    if shared is not True:
        return ToolOutput(_json(shared))
    # Fixed allow-list: attributes the model asks for by name are filtered the same way.
    try:
        attributes = await _state(ctx).reader.get_device_attributes(args.device_id, args.attributes)
    except InventoryNotFoundError:
        return ToolOutput(f"Device '{args.device_id}' not found.", is_error=True)
    except InventoryAccessError:
        return _NO_ACCESS
    except BudgetExceededError:
        return _RATE_LIMITED
    kept, withheld = filter_nautobot_attributes(ctx.sharing, attributes)
    result: dict[str, Any] = {"attributes": kept}
    if withheld:
        # attribute -> {"not_shared": <class>}; an attribute in no category is not listed
        result["withheld_attributes"] = withheld
    return json_output(ctx, result)


INVENTORY_TOOLS: tuple[Tool, ...] = (
    Tool(
        "list_inventories",
        "Saved inventories available to the user: id, name, type (filter or static), scope and "
        "description. Needs no switch; the free-text description needs the content switch.",
        NoInput,
        _list_inventories,
    ),
    Tool(
        "resolve_inventory",
        "Devices of one saved inventory (resolved against Nautobot now): total_count, counts by "
        "role / platform / location / status for ALL devices, and up to `limit` devices with the "
        "requested fields. Use the counts for 'how many' questions. Needs the inventory switch "
        "(total_count is always shown); addresses and serials also need the addresses switch, "
        "custom fields the custom fields switch.",
        ResolveInput,
        _resolve_inventory,
    ),
    Tool(
        "search_devices",
        "Find devices by part of their name across Nautobot (not limited to one inventory); "
        "withheld_fields says what was left out. Needs the inventory switch; the primary IP "
        "also needs the addresses switch.",
        SearchInput,
        _search_devices,
    ),
    Tool(
        "get_device_attributes",
        "Nautobot attributes of one device (by id from another result), optionally only some; "
        "withheld_attributes says which were left out and why. The interfaces attribute "
        "includes each interface's mac_address. Needs the inventory switch; addresses, custom "
        "fields and config context also need their own switches.",
        AttributesInput,
        _get_device_attributes,
    ),
)

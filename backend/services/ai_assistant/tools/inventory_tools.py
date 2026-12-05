"""Tools for the inventory surface: answer questions about saved inventories and devices.

Pure reads over Nautobot data as the calling user. Everything that identifies or describes devices
is class B (inventory data) and is replaced by a ``not_shared`` marker unless the user opted in;
only the size of an inventory is always shown. The names of saved inventories are always listed;
their free-text description needs the content switch.
"""

from __future__ import annotations

import json
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from services.ai_assistant.controller_reader import BudgetExceededError
from services.ai_assistant.data_sharing import (
    DataClass,
    filter_nautobot_attributes,
    gated,
    not_shared_marker,
)
from services.ai_assistant.inventory_contract import (
    InventoryAccessError,
    InventoryNotFoundError,
    InventoryQueryError,
)
from services.ai_assistant.tools.base import Tool, ToolContext, ToolOutput
from services.ai_assistant.tools.inventory_common import (
    DEVICE_FIELDS,
    NO_ACCESS,
    RATE_LIMITED,
    DeviceField,
    allowed_fields,
    group_counts,
    inventory_state,
    project,
    record_inventory_source,
)
from services.ai_assistant.tools.output import gate, json_output, json_text

MAX_DEVICES_LISTED = 50


# -- inputs -----------------------------------------------------------------------------------


class NoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ResolveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    inventory_id: int = Field(ge=1)
    limit: int = Field(default=20, ge=1, le=MAX_DEVICES_LISTED)
    fields: list[DeviceField] = Field(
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
    attributes: list[Annotated[str, StringConstraints(min_length=1, max_length=100)]] | None = (
        Field(
            default=None, max_length=50, description="Only these Nautobot attributes; omit for all"
        )
    )


# -- helpers ----------------------------------------------------------------------------------

_NOT_FOUND = ToolOutput("That inventory does not exist or you cannot access it.", is_error=True)
_QUERY_FAILED = ToolOutput(
    "Nautobot could not evaluate that inventory: a condition failed, so the device list would be "
    "wrong. Nothing is shown and this is not '0 devices'. Tell the user to try again.",
    is_error=True,
)


# -- handlers ---------------------------------------------------------------------------------


async def _list_inventories(ctx: ToolContext, args: NoInput) -> ToolOutput:
    try:
        rows = await inventory_state(ctx).reader.list_inventories()
    except InventoryAccessError:
        return NO_ACCESS
    if not rows:
        return ToolOutput("No saved inventories are available to you.")
    if not ctx.sharing.allows(DataClass.CONTENT):
        rows = [_without_description(r) for r in rows]
    listing = {"total": len(rows), "inventories": rows}
    return ToolOutput(json.dumps(listing, default=str))


def _without_description(row: dict[str, Any]) -> dict[str, Any]:
    """A saved inventory's description is free text (another user may have written a global
    one), so it is content class (D1-a); names, types and scopes stay ungated."""
    if not row.get("description"):
        return row
    return {**row, "description": not_shared_marker(DataClass.CONTENT)}


async def _resolve_inventory(ctx: ToolContext, args: ResolveInput) -> ToolOutput:
    ctx.audit_refs.add(f"inventory:{args.inventory_id}")
    try:
        resolved = await inventory_state(ctx).reader.resolve_inventory(args.inventory_id)
    except InventoryNotFoundError:
        return _NOT_FOUND
    except InventoryAccessError:
        return NO_ACCESS
    except BudgetExceededError:
        return RATE_LIMITED
    except InventoryQueryError:
        return _QUERY_FAILED
    devices: list[dict[str, Any]] = resolved["devices"]
    truncated = False
    result: dict[str, Any] = {
        "inventory": {k: resolved.get(k) for k in ("id", "name", "inventory_type")},
        "total_count": len(devices),
    }
    if ctx.sharing.allows(DataClass.INVENTORY):
        fields, withheld = allowed_fields(ctx.sharing, args.fields)
        result["counts_by"] = group_counts(devices)
        result["devices"] = [project(d, fields) for d in devices[: args.limit]]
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
    if (blocked := gate(ctx, DataClass.INVENTORY, indent=1)) is not None:
        return blocked
    try:
        devices = await inventory_state(ctx).reader.search_devices(args.search, args.limit)
    except InventoryAccessError:
        return NO_ACCESS
    except BudgetExceededError:
        return RATE_LIMITED
    record_inventory_source(ctx)
    if not devices:
        return ToolOutput("No devices match.")
    fields, withheld = allowed_fields(
        ctx.sharing, ["name", "role", "platform", "location", "primary_ip4"]
    )
    result: dict[str, Any] = {"devices": [project(d, fields) for d in devices]}
    if withheld:
        result["withheld_fields"] = withheld  # field -> marker of the setting not enabled
    return json_output(ctx, result)


async def _get_device_attributes(ctx: ToolContext, args: AttributesInput) -> ToolOutput:
    shared = gated(ctx.sharing, DataClass.INVENTORY, True)
    if shared is not True:
        return ToolOutput(json_text(shared))
    # Fixed allow-list: attributes the model asks for by name are filtered the same way.
    try:
        attributes = await inventory_state(ctx).reader.get_device_attributes(
            args.device_id, args.attributes
        )
    except InventoryNotFoundError:
        return ToolOutput(f"Device '{args.device_id}' not found.", is_error=True)
    except InventoryAccessError:
        return NO_ACCESS
    except BudgetExceededError:
        return RATE_LIMITED
    record_inventory_source(ctx)
    kept, withheld = filter_nautobot_attributes(ctx.sharing, attributes)
    result: dict[str, Any] = {}
    if args.attributes:
        # Named but neither shown nor withheld: not on the device (or in no category). Said before
        # the attributes, so the model can tell "not there" from "empty".
        missing = [n for n in args.attributes if n not in kept and n not in withheld]
        if missing:
            result["attributes_not_returned"] = missing
    result["attributes"] = kept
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

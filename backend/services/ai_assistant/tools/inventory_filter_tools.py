"""Tools that let the inventory assistant build a filter: reference, value lookup, preview, propose.

``preview_filter`` is a pure read. ``propose_inventory`` is a proposal: it checks the filter and
shows it to the user, who applies it to the inventory builder as unsaved state and saves it
themselves. Nothing here persists an inventory (doc/ai_toolchain/REFERENCE.md §1).

The vocabulary names these tools spell (``list_field_values``, the value spelling of the preview and
the proposal) follow the inventory switch, although the same names are class A on the general
surface: the inventory surface is stricter on purpose (doc/ai_toolchain/nautobot.md, §31).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from models.sources_nautobot import CONTACT_TEAM_FIELD, LogicalOperation
from services.ai_assistant.controller_reader import BudgetExceededError
from services.ai_assistant.data_sharing import DataClass, not_shared_marker
from services.ai_assistant.inventory_contract import InventoryAccessError, InventoryQueryError
from services.ai_assistant.inventory_filter import (
    FilterInput,
    build_condition_tree,
    canonicalize_values,
    conditions_of,
    field_data_class,
    load_value_lists,
    structure_errors,
    value_list_fields,
)
from services.ai_assistant.knowledge_loader import load_knowledge
from services.ai_assistant.tools.base import Tool, ToolContext, ToolOutput
from services.ai_assistant.tools.inventory_common import (
    NO_ACCESS,
    RATE_LIMITED,
    allowed_fields,
    group_counts,
    inventory_state,
    project,
    record_inventory_source,
)
from services.ai_assistant.tools.output import gate, json_output, json_text
from utils.inventory_converter import tree_to_operations

MAX_VALUES_LISTED = 100
MAX_SAMPLE_DEVICES = 10
SAMPLE_FIELDS = ["name", "role", "location", "status", "primary_ip4"]


class NoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FieldValuesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: Literal[
        "location",
        "role",
        "status",
        "tag",
        "device_type",
        "manufacturer",
        "platform",
        "tenant",
        "contact_team",
    ]
    contains: str | None = Field(
        default=None, max_length=100, description="Only names containing this text"
    )


class ProposeInput(FilterInput):
    summary: str = Field(
        min_length=1,
        max_length=300,
        description="One line telling the user what the filter selects",
    )


_QUERY_FAILED = ToolOutput(
    "Nautobot could not evaluate the filter: a condition failed (Nautobot unreachable or the "
    "filter was rejected). Nothing was proposed and the result is not '0 devices'. Check the "
    "values, or tell the user to try again.",
    is_error=True,
)


_NAMES_FAILED = ToolOutput(
    "The names could not be read from Nautobot. This is not an empty list and nothing was "
    "proposed; tell the user to try again.",
    is_error=True,
)


@dataclass(frozen=True)
class _Prepared:
    tree: dict[str, Any]
    operations: list[LogicalOperation]
    warnings: list[str]
    # The data class the user has not shared that the filter would touch, if any. Running such a
    # filter and reporting a count would tell the model whether a guessed device name, address
    # or custom-field value exists, so a filter like that is checked but never run.
    withheld: DataClass | None = None


def _withheld_class(ctx: ToolContext, args: FilterInput) -> DataClass | None:
    needed = {DataClass.INVENTORY, *(field_data_class(c.field) for c in conditions_of(args))}
    for data_class in (DataClass.INVENTORY, DataClass.ADDRESSES, DataClass.CUSTOM_FIELDS):
        if data_class in needed and not ctx.sharing.allows(data_class):
            return data_class
    return None


def _invalid(errors: list[str]) -> ToolOutput:
    listing = "\n".join(f"- {e}" for e in errors)
    return ToolOutput(f"The filter is invalid:\n{listing}\nFix it and try again.", is_error=True)


async def _prepare(ctx: ToolContext, args: FilterInput) -> _Prepared | ToolOutput:
    """Check the filter, spell its values as Nautobot does and turn it into operations."""
    errors = structure_errors(args)
    if errors:
        return _invalid(errors)
    reader = inventory_state(ctx).reader
    fields = value_list_fields(args)
    try:
        known = await load_value_lists(reader.field_values, fields)
    except InventoryAccessError:
        return NO_ACCESS
    except InventoryQueryError:
        return _NAMES_FAILED
    except BudgetExceededError:
        return RATE_LIMITED
    if fields:  # a filter without a spelled field reads nothing here
        record_inventory_source(ctx)
    fixed, errors = canonicalize_values(
        args, known, show_names=ctx.sharing.allows(DataClass.INVENTORY)
    )
    if errors:
        return _invalid(errors)
    warnings = [
        f"The values of {field} could not be verified (Nautobot returned no list)."
        for field, rows in known.items()
        if not rows
    ]
    tree = build_condition_tree(fixed)
    return _Prepared(
        tree=tree,
        operations=tree_to_operations(tree),
        warnings=warnings,
        withheld=_withheld_class(ctx, args),
    )


async def _devices(ctx: ToolContext, prepared: _Prepared) -> list[dict[str, Any]] | ToolOutput:
    try:
        devices = await inventory_state(ctx).reader.preview_operations(prepared.operations)
    except InventoryAccessError:
        return NO_ACCESS
    except BudgetExceededError:
        return RATE_LIMITED
    except InventoryQueryError:
        return _QUERY_FAILED
    record_inventory_source(ctx)
    return devices


async def _get_inventory_reference(ctx: ToolContext, args: NoInput) -> ToolOutput:
    return ToolOutput(load_knowledge("inventory_reference"))


async def _list_field_values(ctx: ToolContext, args: FieldValuesInput) -> ToolOutput:
    if (blocked := gate(ctx, DataClass.INVENTORY, indent=1)) is not None:
        return blocked
    try:
        rows = await inventory_state(ctx).reader.field_values(args.field)
    except InventoryAccessError:
        return NO_ACCESS
    except InventoryQueryError:
        return _NAMES_FAILED
    except BudgetExceededError:
        return RATE_LIMITED
    record_inventory_source(ctx)
    names = [str(r["value"]) for r in rows]
    if args.contains:
        needle = args.contains.lower()
        prefixed = args.field == CONTACT_TEAM_FIELD
        names = [n for n in names if needle in (n.partition(":")[2] if prefixed else n).lower()]
    result: dict[str, Any] = {
        "field": args.field,
        "total": len(names),
        "values": names[:MAX_VALUES_LISTED],
    }
    if len(names) > MAX_VALUES_LISTED:
        result["note"] = f"Showing {MAX_VALUES_LISTED}; narrow it with `contains`."
    return json_output(ctx, result, truncated=len(names) > MAX_VALUES_LISTED)


def _summary(ctx: ToolContext, devices: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {"total_count": len(devices)}
    if ctx.sharing.allows(DataClass.INVENTORY):
        fields, _withheld = allowed_fields(ctx.sharing, SAMPLE_FIELDS)
        result["counts_by"] = group_counts(devices)
        result["devices"] = [project(d, fields) for d in devices[:MAX_SAMPLE_DEVICES]]
    else:
        result["devices"] = not_shared_marker(DataClass.INVENTORY)
    return result


async def _preview_filter(ctx: ToolContext, args: FilterInput) -> ToolOutput:
    prepared = await _prepare(ctx, args)
    if isinstance(prepared, ToolOutput):
        return prepared
    if prepared.withheld is not None:
        result: dict[str, Any] = {
            "valid": True,
            "total_count": not_shared_marker(prepared.withheld),
        }
        return ToolOutput(json_text(result))
    devices = await _devices(ctx, prepared)
    if isinstance(devices, ToolOutput):
        return devices
    result = _summary(ctx, devices)
    if prepared.warnings:
        result["warnings"] = prepared.warnings
    return json_output(ctx, result)


async def _propose_inventory(ctx: ToolContext, args: ProposeInput) -> ToolOutput:
    prepared = await _prepare(ctx, args)
    if isinstance(prepared, ToolOutput):
        return prepared
    total_count: int | None = None
    if prepared.withheld is None:
        devices = await _devices(ctx, prepared)
        if isinstance(devices, ToolOutput):
            return devices
        total_count = len(devices)
    proposal = {
        "kind": "inventory",
        "summary": args.summary,
        "tree": prepared.tree,
        "total_count": total_count,
        "warnings": prepared.warnings,
    }
    shown = (
        f"The filter matches {total_count} devices."
        if total_count is not None
        else "The device count is not shared with you (see below), so the user sees it only in "
        "the builder."
    )
    message = (
        f"{shown} It was shown to the user with Apply/Reject and is NOT applied yet; do not say "
        "it was. They review it in the inventory builder and save it themselves. Briefly say "
        "what it selects."
    )
    if prepared.withheld is not None:
        marker = not_shared_marker(prepared.withheld)
        message += f" Count withheld: {marker['message']}"
    if total_count == 0:
        message += " It matches 0 devices: tell the user."
    if prepared.warnings:
        message += " Warnings: " + " ".join(prepared.warnings)
    return ToolOutput(message, proposal=proposal)


_FILTER_HELP = (
    "A filter: `logic` (AND/OR) combining `conditions` [{field, operator, value}] and `groups` "
    "[{logic, negate, conditions}]. Read get_inventory_reference first."
)

INVENTORY_FILTER_TOOLS: tuple[Tool, ...] = (
    Tool(
        "get_inventory_reference",
        "How the inventory builder selects devices: fields, operators per field, value formats, "
        "AND/OR/NOT, recipes. Read it before your first filter.",
        NoInput,
        _get_inventory_reference,
    ),
    Tool(
        "list_field_values",
        "Nautobot's real names for a filter field (location, role, status, tag, device_type, "
        "manufacturer, platform, tenant, contact_team). Use it to find the exact value for what "
        "the user said. Needs the inventory switch.",
        FieldValuesInput,
        _list_field_values,
    ),
    Tool(
        "preview_filter",
        "Run a filter now without proposing it: returns total_count, counts by "
        "role/platform/location/status and a few sample devices. "
        f"{_FILTER_HELP} Needs the inventory switch, and the addresses or custom fields switch "
        "for a condition on such a field; otherwise the filter is checked but not run.",
        FilterInput,
        _preview_filter,
    ),
    Tool(
        "propose_inventory",
        "Propose a filter as a new inventory. The filter is checked (operators, real values) and "
        "shown to the user, who applies it to the builder and saves it; you cannot save. "
        f"{_FILTER_HELP} Also needs a one-line `summary`. Needs no switch; the device count "
        "needs the switches preview_filter needs.",
        ProposeInput,
        _propose_inventory,
    ),
)

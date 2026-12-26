"""Glossary words in Ask the Net (GENERIC_QUERY.md §66.17).

A word the administrators defined as an inventory filter ("not-lab", "core") is evaluated by the
server, exactly as the inventory builder would, and restricts the rows of a dataset query. The
model never translates the filter.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from services.ai_assistant.controller_reader import BudgetExceededError
from services.ai_assistant.data_sharing import DataClass, not_shared_marker
from services.ai_assistant.inventory_contract import (
    InventoryAccessError,
    InventoryQueryError,
    InventoryReader,
)
from services.ai_assistant.inventory_filter import (
    FilterInput,
    build_condition_tree,
    canonicalize_values,
    describe_condition_tree,
    load_value_lists,
    value_list_fields,
)
from services.ai_assistant.tools.base import Tool, ToolContext, ToolOutput
from services.ai_assistant.tools.glossary_tools import GlossaryInput, unshared_class
from services.ai_assistant.tools.output import gate, json_output
from services.datasets.query import DatasetError
from utils.inventory_converter import tree_to_operations

_UNREADABLE = "The glossary term could not be evaluated (Nautobot or permission)."


async def _definition(
    ctx: ToolContext, reader: InventoryReader, entry: dict[str, Any]
) -> FilterInput:
    """The stored filter, checked again against the user's switches and Nautobot's names."""
    try:
        filter_ = FilterInput.model_validate(entry["payload"])
    except ValidationError as exc:
        raise DatasetError(f"The term '{entry['term']}' has an invalid definition.") from exc
    blocked = unshared_class(ctx, filter_)
    if blocked is not None:
        marker = not_shared_marker(blocked)
        raise DatasetError(f"The term '{entry['term']}' cannot be used: {marker['message']}")
    known = await load_value_lists(reader.field_values, value_list_fields(filter_))
    fixed, mismatches = canonicalize_values(filter_, known, show_names=False)
    if mismatches or any(not rows for rows in known.values()):
        raise DatasetError(
            f"The term '{entry['term']}' names a value Nautobot no longer has; ask an "
            "administrator to update the glossary."
        )
    return fixed


async def term_device_ids(ctx: ToolContext, reader: InventoryReader, term: str) -> dict[str, str]:
    """``{device id: name}`` of the devices the word selects; ``DatasetError`` otherwise."""
    try:
        entries = await reader.lookup(term)
        if not entries:
            close = await reader.suggest(term)
            hint = f" Did the user mean: {', '.join(close)}?" if close else " Ask the user."
            raise DatasetError(f"No glossary entry is called '{term}'.{hint}")
        definition = await _definition(ctx, reader, entries[0])
        devices = await reader.preview_operations(
            tree_to_operations(build_condition_tree(definition))
        )
    except (InventoryAccessError, InventoryQueryError) as exc:
        raise DatasetError(_UNREADABLE) from exc
    except BudgetExceededError as exc:
        raise DatasetError("Too many Nautobot reads; try again shortly") from exc
    return {device["id"]: device.get("name") or "" for device in devices}


async def _get_glossary(ctx: ToolContext, args: GlossaryInput) -> ToolOutput:
    if (blocked := gate(ctx, DataClass.INVENTORY, indent=1)) is not None:
        return blocked
    try:
        reader = await ctx.extras["dataset_reader"].inventory()
        entries = await reader.lookup(args.term)
        if not entries:
            close = await reader.suggest(args.term)
            return json_output(ctx, {"term": args.term, "entries": [], "did_you_mean": close})
        views = [await _view(ctx, reader, entry) for entry in entries]
    except DatasetError, InventoryAccessError, InventoryQueryError:
        return ToolOutput("The glossary cannot be read (permission or source).", is_error=True)
    except BudgetExceededError:
        return ToolOutput("Too many Nautobot reads; try again shortly", is_error=True)
    if source_id := ctx.extras["dataset_reader"].source_id:
        ctx.audit_refs.add(f"nautobot:{source_id}")
    return json_output(ctx, {"term": args.term, "entries": views})


async def _view(ctx: ToolContext, reader: InventoryReader, entry: dict[str, Any]) -> dict[str, Any]:
    """What one entry selects, checked as ``query_dataset`` checks it: a stale or withheld
    definition is named, never described."""
    item: dict[str, Any] = {"term": entry["term"], "aliases": entry["aliases"]}
    try:
        definition = await _definition(ctx, reader, entry)
    except DatasetError as exc:
        return item | {"stale": True, "problem": str(exc)}
    return item | {"selects": describe_condition_tree(build_condition_tree(definition))}


def build_dataset_glossary_tools() -> tuple[Tool, ...]:
    return (
        Tool(
            "get_glossary",
            "Look up a local word or acronym for a group of devices (for example 'core' or "
            "'not-lab') that the administrators defined. Returns what it selects; to use it, pass "
            "the word as 'term' to query_dataset. Needs the inventory data switch.",
            GlossaryInput,
            _get_glossary,
        ),
    )

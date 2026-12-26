"""Whole lists of prefixes and IP addresses as Nautobot returns them, for callers that filter,
count and group the rows themselves (the Ask the Net datasets)."""

from __future__ import annotations

from typing import Any

from nautobot_read.context import QueryContext

_PREFIX_ROW = (
    "id prefix type status { name } role { name } namespace { name } description "
    "tenant { name } vlan { vid name } locations { name } tags { name } parent { prefix }"
)
_IP_ROW = (
    "id address dns_name type description status { name } role { name } "
    "parent { prefix namespace { name } } tenant { name } tags { name }"
)


async def list_prefix_rows(
    ctx: QueryContext,
    filters: dict[str, list[str]],
    *,
    max_items: int,
    custom_fields: bool = False,
) -> list[dict[str, Any]]:
    """Every prefix that matches ``filters`` (Nautobot filter names, chosen by code). Raises
    ``TooManyRowsError`` above ``max_items``: never a cut list."""
    return await _rows(ctx, "prefixes", _PREFIX_ROW, filters, max_items, custom_fields)


async def list_ip_address_rows(
    ctx: QueryContext,
    filters: dict[str, list[str]],
    *,
    max_items: int,
    custom_fields: bool = False,
) -> list[dict[str, Any]]:
    """Like ``list_prefix_rows``, for IP addresses."""
    return await _rows(ctx, "ip_addresses", _IP_ROW, filters, max_items, custom_fields)


async def _rows(
    ctx: QueryContext,
    root: str,
    selection: str,
    filters: dict[str, list[str]],
    max_items: int,
    custom_fields: bool,
) -> list[dict[str, Any]]:
    if custom_fields:
        selection = f"{selection} _custom_field_data"
    return await ctx.client.list_all(root, selection, filters, max_items=max_items)

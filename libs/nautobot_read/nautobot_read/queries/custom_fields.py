"""The custom field definitions of one object type (REST: GraphQL has no definition list)."""

from __future__ import annotations

from typing import Any

from nautobot_read.client import NautobotError
from nautobot_read.context import QueryContext

_LIMIT = 500
_MAX_PAGES = 20
_UNEXPECTED = "Nautobot sent an unexpected custom field list."
_WITH_CHOICES = frozenset({"select", "multi-select"})
# The argument goes into the URL, so only these are accepted.
_CONTENT_TYPES = frozenset(
    {"dcim.device", "dcim.devicetype", "dcim.location", "ipam.prefix", "ipam.ipaddress"}
)


async def list_custom_fields(ctx: QueryContext, content_type: str) -> list[dict[str, Any]]:
    """``key``, ``label``, ``description``, ``type`` and ``choices`` of every custom field of
    ``content_type`` (for example ``dcim.device``), by key. Never partial: a list longer than the
    page cap raises ``NautobotError``."""
    if content_type not in _CONTENT_TYPES:
        raise ValueError(f"Unsupported content type {content_type!r}")
    rows = await _results(ctx, f"extras/custom-fields/?content_types={content_type}")
    fields = [_field(row) for row in rows]
    choices: dict[str, list[str]] = {}
    if any(f["type"] in _WITH_CHOICES for f in fields):
        for choice in await _results(ctx, "extras/custom-field-choices/?"):
            owner = (choice.get("custom_field") or {}).get("id")
            choices.setdefault(owner, []).append(str(choice.get("value", "")))
    pairs = zip(fields, rows, strict=True)
    complete = [f | {"choices": choices.get(row.get("id"), [])} for f, row in pairs]
    return sorted(complete, key=lambda f: f["key"])


def _field(row: dict[str, Any]) -> dict[str, Any]:
    kind = row.get("type")
    return {
        "key": str(row.get("key") or ""),
        "label": str(row.get("label") or ""),
        "description": str(row.get("description") or ""),
        "type": str(kind.get("value") if isinstance(kind, dict) else kind or ""),
    }


async def _results(ctx: QueryContext, endpoint: str) -> list[dict[str, Any]]:
    """Every row of a REST list, page by page; ``endpoint`` ends where the paging starts."""
    joiner = "" if endpoint.endswith("?") else "&"
    rows: list[dict[str, Any]] = []
    for page in range(_MAX_PAGES):
        data = await ctx.client.rest_get(
            f"{endpoint}{joiner}limit={_LIMIT}&offset={page * _LIMIT}"
        )
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise NautobotError(_UNEXPECTED)
        rows.extend(data["results"])
        if not data.get("next"):
            return rows
    raise NautobotError("Nautobot has too many custom field entries to read them all.")

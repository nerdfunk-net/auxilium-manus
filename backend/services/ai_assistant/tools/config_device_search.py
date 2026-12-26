"""``search_config_backups`` over devices from the inventory: filters and ``match='absent'``
(doc/ai_toolchain/GENERIC_QUERY.md §66.20).

Every selected device is in exactly one group: with a match, without one (its file was read
completely) or unknown. An unknown device is never reported as "does not have it".
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import Any

from models.reports import Filter
from services.ai_assistant.config_backup import ConfigBackupError
from services.ai_assistant.config_device_scan import (
    DeviceFilter,
    DeviceInventory,
    DeviceResult,
    DeviceSearchResult,
)
from services.ai_assistant.data_sharing import DataClass
from services.ai_assistant.results.permissions import CONFIG_DEVICE_SEARCH
from services.ai_assistant.tools.base import ToolContext, ToolOutput
from services.ai_assistant.tools.config_search_input import SearchConfigBackupsInput
from services.ai_assistant.tools.dataset_terms import term_device_ids
from services.ai_assistant.tools.output import gate
from services.ai_assistant.tools.result_publish import publish_table
from services.datasets.query import DatasetError, in_location

_INVENTORY_PERMISSION = "sources.nautobot:read"


async def search_selected_devices(
    ctx: ToolContext, args: SearchConfigBackupsInput, redact: Callable[[str], str]
) -> ToolOutput:
    """The content switch is already checked; this adds what reading the inventory needs."""
    if (blocked := gate(ctx, DataClass.INVENTORY)) is not None:
        return blocked
    reader = ctx.extras["config_backup_reader"]
    scope = getattr(reader, "scope", None)
    needed = {_INVENTORY_PERMISSION}
    if scope is None or not needed <= await scope.held_permissions(needed):
        return ToolOutput(
            f"Selecting devices needs the permission {_INVENTORY_PERMISSION}.", is_error=True
        )
    try:
        result = await reader.search_devices(
            args.query,
            args.mode,
            args.kind,
            args.case_sensitive,
            args.repository,
            args.limit,
            redact,
            keep=lambda: _selection(ctx, scope, args),
        )
    except (ConfigBackupError, DatasetError) as exc:
        return ToolOutput(str(exc), is_error=True)
    ctx.audit_refs.add(f"config-search:{result.repository}")
    if result.source_id:
        ctx.audit_refs.add(f"nautobot:{result.source_id}")
    return await _publish(ctx, args, result)


async def _selection(
    ctx: ToolContext, scope: DeviceInventory, args: SearchConfigBackupsInput
) -> DeviceFilter:
    ids = None
    if args.term:
        ids = set(await term_device_ids(ctx, await scope.inventory(), args.term))
    place = Filter(field="location", op="eq", value=args.location) if args.location else None
    role = args.role.casefold() if args.role else None

    def accepts(row: dict[str, Any]) -> bool:
        return (
            (ids is None or row["id"] in ids)
            and (place is None or in_location(row.get("location_path"), place))
            and (role is None or str((row.get("role") or {}).get("name") or "").casefold() == role)
        )

    return accepts


def _row(found: DeviceResult) -> dict[str, Any]:
    return {
        "device": found.device,
        "location": found.location or None,
        "result": found.result,
        "reason": found.reason,
        "path": found.path,
        "lines": " | ".join(f"{number}: {text}" for number, text in found.lines) or None,
        "lines_missing": found.lines_missing,
    }


async def _publish(
    ctx: ToolContext, args: SearchConfigBackupsInput, result: DeviceSearchResult
) -> ToolOutput:
    first = "no_match" if args.match == "absent" else "match"
    last = "match" if args.match == "absent" else "no_match"
    order = {first: 0, "unknown": 1, last: 2}
    rows = [_row(d) for d in sorted(result.devices, key=lambda d: (order[d.result], d.device))]
    counts = Counter(d.result for d in result.devices)
    summary: dict[str, Any] = {
        "repository": result.repository,
        "branch": result.branch,
        "kind": result.kind,
        "source": "git backup, not the live devices",
        "devices_selected": len(result.devices),
        "with_match": counts["match"],
        "without_match": counts["no_match"],
        "unknown": counts["unknown"],
        "unknown_reasons": dict(Counter(d.reason for d in result.devices if d.reason)),
    }
    return await publish_table(
        ctx,
        rows,
        kind="config_search",
        data_class=(DataClass.CONTENT, DataClass.INVENTORY),
        permissions=CONFIG_DEVICE_SEARCH,
        note=" ".join(_notes(result, counts)) or None,
        extra=_with_missing_lines(summary, result),
    )


def _missing_lines(result: DeviceSearchResult) -> Counter[str]:
    return Counter(d.lines_missing for d in result.devices if d.lines_missing)


def _with_missing_lines(summary: dict[str, Any], result: DeviceSearchResult) -> dict[str, Any]:
    if not (missing := _missing_lines(result)):
        return summary
    return summary | {
        "matches_without_lines": dict(missing),
        "partial": bool(missing.keys() - {"limit"}),
    }


def _notes(result: DeviceSearchResult, counts: Counter[str]) -> list[str]:
    notes = []
    if not result.devices:
        notes.append("No inventory device matches the filters.")
    if counts["unknown"]:
        notes.append(
            f"{counts['unknown']} device(s) are unknown: say so, and never count them as "
            "devices without the text."
        )
    missing = _missing_lines(result)
    if missing["limit"]:
        notes.append(
            f"The lines of {missing['limit']} device(s) with a match are not shown because of "
            "limit (at most 200); the counts are complete."
        )
    if rest := missing["time_limit"] + missing["not_quotable"]:
        notes.append(
            f"The lines of {rest} device(s) with a match are not shown (out of time, or "
            "withheld by redaction); they still have a match."
        )
    return notes

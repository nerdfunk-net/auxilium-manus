"""Rows of the datasets ``prefixes`` and ``ip_addresses``."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import Any

from nautobot_read.client import NautobotError, TooManyRowsError
from nautobot_read.queries.ipam_rows import list_ip_address_rows, list_prefix_rows

from services.ai_assistant.dataset_loading.common import LoadedRows
from services.datasets.device_custom_fields import DEVICE_PREFIX, unreadable_object_fields
from services.datasets.ipam import MAX_ROWS, PREFIXES, build_ip_rows, build_prefix_rows
from services.datasets.query import DatasetError


async def load_ipam(
    ctx: Any,
    source_id: str | None,
    dataset: str,
    definitions: Sequence[Mapping[str, Any]],
    *,
    fields: Collection[str],
    narrow: Mapping[str, list[str]],
) -> LoadedRows:
    """``definitions`` of the custom fields the query reads; ``narrow`` are Nautobot filters."""
    read, build = (
        (list_prefix_rows, build_prefix_rows)
        if dataset == PREFIXES.name
        else (list_ip_address_rows, build_ip_rows)
    )
    used = [d for d in definitions if DEVICE_PREFIX + d["key"] in fields]
    try:
        found = await read(ctx, dict(narrow), max_items=MAX_ROWS, custom_fields=bool(used))
    except TooManyRowsError as exc:
        raise DatasetError(
            f"More than {MAX_ROWS} rows: narrow the question by prefix, address or namespace."
        ) from exc
    except NautobotError as exc:
        raise DatasetError("Nautobot could not be read") from exc
    notes = tuple(
        f"Some values of {name} do not fit its type and count as empty."
        for name in unreadable_object_fields(found, used)
    )
    refs = frozenset({f"nautobot:{source_id}"} if source_id else ())
    return LoadedRows(rows=build(found, used), notes=notes, refs=refs, device_ids={})

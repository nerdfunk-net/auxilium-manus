"""Rows of the dataset ``devices``."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from services.ai_assistant.dataset_loading.common import LoadedRows, list_inventory, only_ids
from services.datasets.devices import build_device_rows, unreadable_fields


async def load_devices(
    ctx: Any,
    source_id: str | None,
    custom: Sequence[Mapping[str, Any]],
    *,
    wants_custom: bool,
    names: Collection[str] | None,
    ids: Collection[str] | None,
) -> LoadedRows:
    found = only_ids(await list_inventory(ctx, names, custom_fields=wants_custom), ids)
    rows = build_device_rows(found, custom)
    notes = tuple(
        f"Some values of {name} do not fit its type and count as empty."
        for name in unreadable_fields(found, custom)
    )
    return _loaded_devices(rows, found, source_id, notes)


def _loaded_devices(
    rows: list[dict[str, Any]],
    found: Sequence[Mapping[str, Any]],
    source_id: str | None,
    notes: tuple[str, ...],
) -> LoadedRows:
    count = Counter(d.get("name") for d in found)
    return LoadedRows(
        rows=rows,
        notes=notes,
        refs=frozenset({f"nautobot:{source_id}"} if source_id else ()),
        device_ids={d["name"]: d["id"] for d in found if count[d.get("name")] == 1},
    )

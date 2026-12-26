"""Rows of the dataset ``devices``."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from nautobot_read.client import NautobotError, TooManyRowsError
from nautobot_read.queries.locations import list_location_custom_values

from services.ai_assistant.dataset_loading.common import LoadedRows, list_inventory, only_ids
from services.datasets.device_custom_fields import (
    DEVICE_PREFIX,
    DEVICE_TYPE_PREFIX,
    LOCATION_PREFIX,
    CustomFields,
    unreadable_fields,
)
from services.datasets.devices import DETAIL_FIELDS, build_device_rows
from services.datasets.query import DatasetError


async def load_devices(
    ctx: Any,
    source_id: str | None,
    custom: CustomFields,
    *,
    fields: Collection[str],
    names: Collection[str] | None,
    ids: Collection[str] | None,
) -> LoadedRows:
    """``fields`` says what the query reads; only those values are asked of Nautobot."""
    listed = await list_inventory(
        ctx,
        names,
        custom_fields=_reads(fields, DEVICE_PREFIX),
        details=not DETAIL_FIELDS.isdisjoint(fields),
        device_type_custom_fields=_reads(fields, DEVICE_TYPE_PREFIX),
    )
    found = only_ids(listed, ids)
    locations = await _locations(ctx) if _reads(fields, LOCATION_PREFIX) else {}
    rows = build_device_rows(
        found,
        custom.device,
        device_type=custom.device_type,
        location=custom.location,
        locations=locations,
    )
    notes = tuple(
        f"Some values of {name} do not fit its type and count as empty."
        for name in unreadable_fields(found, _asked(custom, fields), locations)
    )
    return _loaded_devices(rows, found, source_id, notes)


def _reads(fields: Collection[str], prefix: str) -> bool:
    return any(name.startswith(prefix) for name in fields)


def _asked(custom: CustomFields, fields: Collection[str]) -> CustomFields:
    """Only the definitions whose values were read."""
    return CustomFields(
        *(tuple(d for d in entries if p + d["key"] in fields) for p, entries in custom.by_prefix())
    )


async def _locations(ctx: Any) -> Mapping[str, Mapping[str, Any]]:
    try:
        return await list_location_custom_values(ctx)
    except TooManyRowsError as exc:
        raise DatasetError("There are too many locations to read their custom fields") from exc
    except NautobotError as exc:
        raise DatasetError("Nautobot could not be read") from exc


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

"""Rows and storage keys of the dataset ``device_data``."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from services.ai_assistant.dataset_loading.common import LoadedRows, list_inventory, only_ids
from services.ai_assistant.redaction import Redactor
from services.datasets.config_backups import InventoryDevice
from services.datasets.device_data import (
    MAX_ROWS,
    KeySeen,
    RecordSeen,
    Withheld,
    build_rows,
    is_secret_storage_key,
)
from services.datasets.query import DatasetError

MAX_KEYS_LISTED = 100
_DETECTION_CHARS = 10_000_000
# Returned columns that are free text and may hold an address.
_TEXT_COLUMNS = ("value", "description", "storage_name")

LoadRecords = Callable[[str, Sequence[str]], dict[str, RecordSeen]]


@dataclass(frozen=True)
class DeviceDataRequest:
    keys: tuple[str, ...]
    share_addresses: bool
    # The request's redactor: it knows the user's credential values.
    redactor: Redactor


async def load_device_data(
    context: Callable[[], Any],
    load_records: LoadRecords,
    request: DeviceDataRequest,
    names: Collection[str] | None,
    ids: Collection[str] | None,
) -> LoadedRows:
    source_id, devices, count = await _devices(context, names, ids)
    if len(devices) * len(request.keys) > MAX_ROWS:
        raise DatasetError(f"More than {MAX_ROWS} rows; name fewer keys or devices")
    ambiguous = frozenset(d.name for d in devices if count[d.name] > 1)
    asked = sorted({d.name for d in devices} - ambiguous)
    records = {
        key: await asyncio.to_thread(load_records, key, asked) if asked else {}
        for key in request.keys
    }
    redactor = request.redactor.fork(max_chars=_DETECTION_CHARS)
    rows = build_rows(
        devices,
        records,
        ambiguous=ambiguous,
        withheld=withheld_check(redactor, request.share_addresses),
        now=datetime.now(UTC),
    )
    loaded = LoadedRows(
        rows=rows,
        notes=_notes(sum(d.name in ambiguous for d in devices)),
        refs=frozenset({f"nautobot:{source_id}"} if source_id else ()),
        device_ids={d.name: d.device_id for d in devices if d.name not in ambiguous},
    )
    if request.share_addresses and _shows_an_address(rows, redactor):
        loaded = replace(loaded, data_classes=frozenset({"addresses"}))
    return loaded


async def _devices(
    context: Callable[[], Any], names: Collection[str] | None, ids: Collection[str] | None
) -> tuple[str | None, list[InventoryDevice], Counter[str]]:
    """The devices asked for, and how many devices of the inventory have each name: a twin the
    ``ids`` leave out still shares the stored record."""
    if names is not None and not names:
        return None, [], Counter()
    ctx = await context()
    listed = await list_inventory(ctx, names)
    devices = [
        InventoryDevice(
            row["id"],
            row.get("name") or "",
            row["location_path"],
            (row.get("platform") or {}).get("name"),
        )
        for row in only_ids(listed, ids)
    ]
    count = Counter(row.get("name") or "" for row in listed)
    return getattr(ctx, "source_id", None), devices, count


def _notes(ambiguous: int) -> tuple[str, ...]:
    if not ambiguous:
        return ()
    return (
        f"{ambiguous} devices share their name with another one; stored data is kept by name, "
        "so nothing is said about them.",
    )


def withheld_check(redactor: Redactor, share_addresses: bool) -> Withheld:
    """Whether the redaction would change a text: then a filter on it would reveal it."""

    def withheld(text: str) -> bool:
        if redactor.redact(text) != text:
            return True
        return not share_addresses and _has_address(redactor, text)

    return withheld


def _has_address(redactor: Redactor, text: str) -> bool:
    return redactor.redact_addresses(text, inside_jinja=True) != text


def _shows_an_address(rows: Sequence[dict[str, Any]], redactor: Redactor) -> bool:
    texts = {row[column] for row in rows for column in _TEXT_COLUMNS if row[column]}
    return any(_has_address(redactor, text) for text in texts)


def detector(redactor: Redactor, share_addresses: bool) -> Withheld:
    """``withheld_check`` on a fork of the request's redactor, which keeps its budget."""
    return withheld_check(redactor.fork(max_chars=_DETECTION_CHARS), share_addresses)


def key_catalogue(keys: Sequence[KeySeen], withheld: Withheld) -> tuple[list[dict[str, Any]], int]:
    """The names a query may use, and how many more there are than are listed. A name or
    description is left out when sharing it would not do."""
    shown = [
        key
        for key in keys
        if not is_secret_storage_key(key.storage_key) and not withheld(key.storage_key)
    ]
    listed = [
        {
            "storage_name": key.storage_key,
            "descriptions": [d for d in key.descriptions if not withheld(d)][:3],
            "records": key.records,
            "last_stored": key.updated.date().isoformat(),
        }
        for key in shown[:MAX_KEYS_LISTED]
    ]
    return listed, len(shown) - len(listed)

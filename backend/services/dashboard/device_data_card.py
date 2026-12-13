"""Pure aggregation behind the Stored Data dashboard card.

Rows come from ``DeviceDataRecordRepository`` (``store-in-db`` records). The attribute is read
with the workflow attribute-path resolver, so the same dotted paths work here as in the workflow
steps. Only scalar values (text, number, boolean) are ever returned or grouped: a dict or list at
the chosen path is "not a single value" and is skipped, so the card cannot be used to read whole
stored documents. Everything is computed in Python: JSON path SQL is not portable.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from models.dashboard import (
    DashboardDeviceDataGroup,
    DashboardDeviceDataResponse,
    DeviceDataMode,
)
from services.workflow_context.attribute_path import resolve_path_in

MAX_RECORDS = 20000
MAX_KEYS = 500
MAX_GROUPS = 20
OTHER_LABEL = "Other values"
MAX_TEXT = 200
MAX_PATHS = 200
PATH_SAMPLE_RECORDS = 50
_MAX_DEPTH = 8

Row = tuple[str, Any, datetime]

_SCALARS = (str, int, float, bool)


def _attribute(data: Any, path: str) -> Any:
    """The attribute of one record; an empty path is the record's own value."""
    return data if not path else resolve_path_in(data, path)


def _scalar(value: Any) -> Any | None:
    """The value when it is a single scalar, else None (missing, dict, list)."""
    return value if isinstance(value, _SCALARS) else None


def _as_text(value: Any) -> str:
    if isinstance(value, bool):
        text = "true" if value else "false"
    else:
        text = value if isinstance(value, str) else str(value)
    return text if len(text) <= MAX_TEXT else text[: MAX_TEXT - 1] + "…"


def _as_number(value: Any) -> float | None:
    """A finite number, or a string holding one; booleans, NaN and infinity are not numbers."""
    if isinstance(value, bool):
        return None
    number: float | None = None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
    return number if number is not None and math.isfinite(number) else None


def _groups(counter: Counter[str]) -> tuple[list[DashboardDeviceDataGroup], bool]:
    ordered = sorted(counter.items(), key=lambda item: (-item[1], item[0]))
    groups = [DashboardDeviceDataGroup(value=v, count=c) for v, c in ordered[:MAX_GROUPS]]
    rest = ordered[MAX_GROUPS:]
    if rest:
        groups.append(
            DashboardDeviceDataGroup(value=OTHER_LABEL, count=sum(c for _, c in rest), other=True)
        )
    return groups, bool(rest)


def _number(mode: str, numbers: list[float]) -> float | None:
    if not numbers:
        return None
    if mode == "sum":
        return sum(numbers)
    if mode == "avg":
        return sum(numbers) / len(numbers)
    return min(numbers) if mode == "min" else max(numbers)


def count_records(*, storage_key: str, total_records: int) -> DashboardDeviceDataResponse:
    """The exact number of devices under the key; no rows are read."""
    return DashboardDeviceDataResponse(
        mode="count_records",
        storage_key=storage_key,
        attribute_path="",
        total_records=total_records,
        number=float(total_records),
    )


def value_of(
    row: Row | None, *, storage_key: str, attribute_path: str, total_records: int
) -> DashboardDeviceDataResponse:
    """One record's value. ``device_name`` is None when no such record exists, and ``value`` is
    None when the record has no single value at the path."""
    base = {
        "mode": "value",
        "storage_key": storage_key,
        "attribute_path": attribute_path,
        "total_records": total_records,
    }
    if row is None:
        return DashboardDeviceDataResponse(**base)
    name, data, updated_at = row
    attribute = _scalar(_attribute(data, attribute_path))
    return DashboardDeviceDataResponse(
        **base,
        value=None if attribute is None else _as_text(attribute),
        device_name=name,
        updated_at=updated_at,
    )


def aggregate(
    rows: Iterable[Row],
    *,
    total_records: int,
    record_limit: int,
    storage_key: str,
    mode: DeviceDataMode,
    attribute_path: str,
    match_value: str | None = None,
) -> DashboardDeviceDataResponse:
    """count_by_value and the numeric modes over the newest ``record_limit`` records."""
    counter: Counter[str] = Counter()
    numbers: list[float] = []
    seen = 0
    skipped = 0
    for _, data, _ in rows:
        seen += 1
        attribute = _scalar(_attribute(data, attribute_path))
        if attribute is None:
            skipped += 1
        elif mode == "count_by_value":
            counter[_as_text(attribute)] += 1
        else:
            number = _as_number(attribute)
            if number is None:
                skipped += 1
            else:
                numbers.append(number)
    base = {
        "mode": mode,
        "storage_key": storage_key,
        "attribute_path": attribute_path,
        "total_records": total_records,
        "skipped": skipped,
    }
    cut = total_records > seen and seen >= record_limit
    if mode != "count_by_value":
        return DashboardDeviceDataResponse(
            **base, matched=len(numbers), number=_number(mode, numbers), truncated=cut
        )
    groups, folded = _groups(counter)
    if match_value is None or not match_value.strip():
        return DashboardDeviceDataResponse(**base, groups=groups, truncated=cut or folded)
    matched = counter.get(match_value, 0)
    return DashboardDeviceDataResponse(
        **base, matched=matched, groups=groups, number=float(matched), truncated=cut or folded
    )


def _plain_key(key: Any) -> bool:
    """A dict key the path syntax can address: no dot, no brackets (they are separators)."""
    text = str(key)
    return bool(text) and not any(char in text for char in ".[]")


def _collect_paths(value: Any, prefix: str, found: set[str], depth: int) -> None:
    if len(found) >= MAX_PATHS:
        return
    if isinstance(value, dict):
        for key, child in value.items():
            if _plain_key(key):
                _collect_paths(child, f"{prefix}.{key}" if prefix else str(key), found, depth + 1)
        return
    if isinstance(value, list):
        # `key[0]` is the first item; a list of records is explored through its first record.
        # A list directly inside a list, or a list at the root, has no addressable path.
        if prefix and value and depth < _MAX_DEPTH:
            _collect_paths(value[0], f"{prefix}[0]", found, depth + 1)
        return
    if isinstance(value, _SCALARS) and (prefix or depth == 0):
        found.add(prefix)


def leaf_paths(datas: Iterable[Any]) -> list[str]:
    """Addressable paths of the scalar leaves in the sampled records, sorted."""
    found: set[str] = set()
    for data in datas:
        _collect_paths(data, "", found, 0)
    return sorted(found)

"""What the loaders share: the loaded rows and the inventory listing."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from nautobot_read.client import NautobotError, TooManyRowsError
from nautobot_read.queries.dcim import list_device_identities

from services.datasets.config_backups import CONFIG_BACKUPS
from services.datasets.query import DatasetError


@dataclass(frozen=True)
class LoadedRows:
    rows: list[dict[str, Any]]
    # Sentences for the model about what the rows cannot say.
    notes: tuple[str, ...]
    # Audit references (ids and configured names only).
    refs: frozenset[str]
    # Inventory id by device name, only for names that are unique.
    device_ids: Mapping[str, str]
    # Permissions the notes were read under, on top of the query's own.
    permissions: frozenset[str] = frozenset()
    # Data classes the values hold beyond what their fields say.
    data_classes: frozenset[str] = frozenset()


async def list_inventory(
    ctx: Any,
    names: Collection[str] | None,
    *,
    custom_fields: bool = False,
    details: bool = False,
    device_type_custom_fields: bool = False,
) -> list[dict[str, Any]]:
    """The inventory devices (all, or those named) as Nautobot returns them."""
    if names is not None and not names:  # Nautobot reads an empty filter as "every device"
        return []
    try:
        return await list_device_identities(
            ctx,
            max_items=CONFIG_BACKUPS.max_rows,
            names=None if names is None else sorted(names),
            custom_fields=custom_fields,
            details=details,
            device_type_custom_fields=device_type_custom_fields,
        )
    except TooManyRowsError as exc:
        raise DatasetError("The inventory has too many devices for this dataset") from exc
    except NautobotError as exc:
        raise DatasetError("Nautobot could not be read") from exc


def shared_names(listed: Sequence[Mapping[str, Any]]) -> frozenset[str]:
    """Names more than one listed device has. Take it before ``only_ids``: what is stored or
    matched by name belongs to a twin the ids leave out as much as to the device kept."""
    count = Counter(row.get("name") or "" for row in listed)
    return frozenset(name for name, seen in count.items() if seen > 1)


def only_ids(found: list[dict[str, Any]], ids: Collection[str] | None) -> list[dict[str, Any]]:
    return found if ids is None else [row for row in found if row["id"] in ids]

"""Custom fields that describe a device: its own, its device type's and its location's
(GENERIC_QUERY.md §66.22). Every object keeps its own column; which one counts is the user's
reading, so nothing is merged."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from nautobot_read.vocabularies import PATH_SEPARATOR

from models.reports import FieldType
from services.datasets.definition import ITEMS_SUFFIX, FieldDef

DEVICE_PREFIX = "cf_"
DEVICE_TYPE_PREFIX = "device_type_cf_"
LOCATION_PREFIX = "location_cf_"
# The column that says which location a location value comes from.
SOURCE_SUFFIX = "__from"
MAX_CHOICES_SHOWN = 30

_TYPES: dict[str, FieldType] = {"date": "date", "integer": "number", "boolean": "boolean"}
_OWNERS = {
    DEVICE_PREFIX: "the device",
    DEVICE_TYPE_PREFIX: "the device type",
    LOCATION_PREFIX: "the location",
}
Definitions = Sequence[Mapping[str, Any]]
Locations = Mapping[str, Mapping[str, Any]]


@dataclass(frozen=True)
class CustomFields:
    """The definitions per object, as Nautobot lists them. One key may be on several."""

    device: Definitions = ()
    device_type: Definitions = ()
    location: Definitions = ()

    def by_prefix(self) -> tuple[tuple[str, Definitions], ...]:
        return (
            (DEVICE_PREFIX, self.device),
            (DEVICE_TYPE_PREFIX, self.device_type),
            (LOCATION_PREFIX, self.location),
        )


def is_custom(name: str) -> bool:
    return name.startswith((DEVICE_PREFIX, DEVICE_TYPE_PREFIX, LOCATION_PREFIX))


def variants(name: str, known: Collection[str]) -> list[str]:
    """The other columns of ``known`` that hold the same custom field key as ``name``."""
    prefix = next((p for p in _OWNERS if name.startswith(p)), None)
    if prefix is None or name.endswith(SOURCE_SUFFIX):
        return []
    key = name.removeprefix(prefix)
    return [other + key for other in _OWNERS if other != prefix and other + key in known]


def custom_field_defs(custom: CustomFields) -> list[FieldDef]:
    names = {p + str(e["key"]) for p, entries in custom.by_prefix() for e in entries}
    found = []
    for prefix, entries in custom.by_prefix():
        for entry in entries:
            name = prefix + str(entry["key"])
            found.append(_definition(prefix, name, entry, variants(name, names)))
            if prefix == LOCATION_PREFIX:
                found.append(_source(name))
    return found


def object_field_defs(definitions: Definitions, owner: str) -> list[FieldDef]:
    """The ``cf_`` fields of a dataset whose rows are the objects that carry them."""
    return [
        _definition(DEVICE_PREFIX, DEVICE_PREFIX + str(e["key"]), e, (), owner) for e in definitions
    ]


def object_values(item: Mapping[str, Any], definitions: Definitions) -> dict[str, Any]:
    row: dict[str, Any] = {}
    stored = item.get("_custom_field_data") or {}
    for field in definitions:
        _put(row, DEVICE_PREFIX + field["key"], field, stored.get(field["key"]))
    return row


def unreadable_object_fields(
    items: Sequence[Mapping[str, Any]], definitions: Definitions
) -> list[str]:
    """Like ``unreadable_fields``, for the rows of ``object_values``."""
    found: dict[str, None] = {}
    for item in items:
        stored = item.get("_custom_field_data") or {}
        row = object_values(item, definitions)
        for field in definitions:
            name = DEVICE_PREFIX + field["key"]
            if stored.get(field["key"]) not in (None, "", []) and row[name] is None:
                found[name] = None
    return list(found)


def _definition(
    prefix: str,
    name: str,
    entry: Mapping[str, Any],
    others: Sequence[str],
    owner: str | None = None,
) -> FieldDef:
    parts = [f'Custom field "{entry["label"]}" of {owner or _OWNERS[prefix]}.']
    if entry.get("description"):
        parts.append(str(entry["description"]))
    if choices := list(entry.get("choices") or [])[:MAX_CHOICES_SHOWN]:
        parts.append(f"Values: {', '.join(choices)}.")
    if prefix == LOCATION_PREFIX:
        parts.append(
            "If the device's location has no value, this is the value of the nearest location "
            f"above it; {name}{SOURCE_SUFFIX} says which."
        )
    multi = entry.get("type") == "multi-select"
    if multi:
        parts.append("Holds several values; filter with eq or in, which match one whole value.")
    if others:
        parts.append(f"The same key is also in {', '.join(others)}.")
    kind = _TYPES.get(str(entry.get("type")), "string")
    return FieldDef(name, kind, " ".join(parts), "custom_fields", multi=multi)


def _source(name: str) -> FieldDef:
    meaning = f"The location the value of {name} comes from."
    return FieldDef(name + SOURCE_SUFFIX, "string", meaning, "custom_fields")


def custom_values(
    device: Mapping[str, Any], custom: CustomFields, locations: Locations
) -> dict[str, Any]:
    """The custom columns of one device row."""
    row: dict[str, Any] = {}
    own = device.get("_custom_field_data") or {}
    of_type = (device.get("device_type") or {}).get("_custom_field_data") or {}
    for prefix, entries, stored in (
        (DEVICE_PREFIX, custom.device, own),
        (DEVICE_TYPE_PREFIX, custom.device_type, of_type),
    ):
        for field in entries:
            _put(row, prefix + field["key"], field, stored.get(field["key"]))
    for field in custom.location:
        name = LOCATION_PREFIX + field["key"]
        stored, place = _inherited(device, field["key"], locations)
        _put(row, name, field, stored)
        row[name + SOURCE_SUFFIX] = place if row[name] is not None else None
    return row


def _put(row: dict[str, Any], name: str, field: Mapping[str, Any], stored: Any) -> None:
    kind = str(field.get("type"))
    row[name] = _value(kind, stored)
    if kind == "multi-select" and isinstance(stored, list):
        row[name + ITEMS_SUFFIX] = [str(item) for item in stored]


def _inherited(device: Mapping[str, Any], key: str, locations: Locations) -> tuple[Any, str | None]:
    """The stored value of the nearest location (own first, then upwards) that has one."""
    current = str((device.get("location") or {}).get("id") or "")
    seen: set[str] = set()
    while current in locations and current not in seen:
        seen.add(current)
        location = locations[current]
        stored = (location.get("_custom_field_data") or {}).get(key)
        if stored not in (None, "", []):
            return stored, _path(current, locations)
        current = str((location.get("parent") or {}).get("id") or "")
    return None, None


def _path(location_id: str, locations: Locations) -> str:
    """``Parent → Name``: two locations may share a name."""
    names: list[str] = []
    seen: set[str] = set()
    current = location_id
    while current in locations and current not in seen:
        seen.add(current)
        names.append(str(locations[current].get("name")))
        current = str((locations[current].get("parent") or {}).get("id") or "")
    return PATH_SEPARATOR.join(reversed(names))


def unreadable_fields(
    devices: Sequence[Mapping[str, Any]], custom: CustomFields, locations: Locations
) -> list[str]:
    """The custom columns with a stored value that does not fit the field's type."""
    found: dict[str, None] = {}
    for device in devices:
        row = custom_values(device, custom, locations)
        own = device.get("_custom_field_data") or {}
        of_type = (device.get("device_type") or {}).get("_custom_field_data") or {}
        for prefix, entries in custom.by_prefix():
            for field in entries:
                key, name = field["key"], prefix + field["key"]
                if prefix == LOCATION_PREFIX:
                    stored = _inherited(device, key, locations)[0]
                else:
                    stored = (own if prefix == DEVICE_PREFIX else of_type).get(key)
                if stored not in (None, "", []) and row[name] is None:
                    found[name] = None
    return list(found)


def _value(kind: str, value: Any) -> Any:
    """One stored value in the shape its field type needs; anything empty or unreadable is
    ``None``."""
    if value is None or value == "" or value == []:
        return None
    if kind == "integer":
        return integer(value)
    if kind == "boolean":
        if isinstance(value, str):
            return {"true": True, "false": False}.get(value.strip().casefold())
        return value if isinstance(value, bool) else None
    if kind != "json" and isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return json.dumps(value) if isinstance(value, (dict, list)) else str(value)


def integer(value: Any) -> int | None:
    """The whole number ``value`` stands for, else ``None``."""
    if isinstance(value, bool):
        return None
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    try:
        return int(str(value).strip())
    except ValueError:
        return None

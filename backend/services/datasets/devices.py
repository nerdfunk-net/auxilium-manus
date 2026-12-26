"""The dataset ``devices``: one row per inventory device, with every custom field Nautobot
defines for devices (GENERIC_QUERY.md §66.16). The fields are built from the definitions, so a
new custom field needs no code."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from models.reports import FieldType
from services.datasets.definition import DatasetDef, FieldDef

CUSTOM_PREFIX = "cf_"
MAX_ROWS = 5000
MAX_CHOICES_SHOWN = 30
NAUTOBOT_READ = "sources.nautobot:read"

_TYPES: dict[str, FieldType] = {"date": "date", "integer": "number", "boolean": "boolean"}

_STANDARD = (
    FieldDef("device_name", "string", "Inventory name of the device.", "inventory"),
    FieldDef(
        "location",
        "string",
        "Location of the device, as a path. eq / in also match every location below the named "
        "one; group_by uses the full path and does not add child locations to their parent.",
        "inventory",
        hierarchy=True,
    ),
    FieldDef("role", "string", "Role, for example Network.", "inventory"),
    FieldDef("status", "string", "Status, for example Active.", "inventory"),
    FieldDef("platform", "string", "Platform of the device.", "inventory"),
    FieldDef("device_type", "string", "Device type model.", "inventory"),
    FieldDef("tenant", "string", "Tenant the device belongs to.", "inventory"),
    FieldDef("serial", "string", "Serial number.", "addresses"),
    FieldDef("primary_ip4", "string", "Primary IPv4 address with its mask.", "addresses"),
)

# What is known without reading Nautobot: enough to check the base rights and to list it.
DEVICES = DatasetDef(
    name="devices",
    label="Inventory devices",
    description=(
        "One row per inventory device: location, role, status, tenant and every custom field "
        "(for example an end of support date). Documented values, not live state."
    ),
    base_permissions=frozenset({NAUTOBOT_READ}),
    base_sharing=frozenset({"inventory"}),
    max_rows=MAX_ROWS,
    fields=_STANDARD,
)


def devices_dataset(custom_fields: Sequence[Mapping[str, Any]]) -> DatasetDef:
    return DatasetDef(
        name=DEVICES.name,
        label=DEVICES.label,
        description=DEVICES.description,
        base_permissions=DEVICES.base_permissions,
        base_sharing=DEVICES.base_sharing,
        max_rows=MAX_ROWS,
        fields=(*_STANDARD, *(_custom(entry) for entry in custom_fields)),
    )


def _custom(entry: Mapping[str, Any]) -> FieldDef:
    parts = [f'Custom field "{entry["label"]}".']
    if entry.get("description"):
        parts.append(str(entry["description"]))
    if choices := list(entry.get("choices") or [])[:MAX_CHOICES_SHOWN]:
        parts.append(f"Values: {', '.join(choices)}.")
    return FieldDef(
        f"{CUSTOM_PREFIX}{entry['key']}",
        _TYPES.get(str(entry.get("type")), "string"),
        " ".join(parts),
        "custom_fields",
    )


def build_device_rows(
    devices: Sequence[Mapping[str, Any]], custom_fields: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """``devices`` are Nautobot rows with ``location_path`` and ``_custom_field_data``."""
    rows = []
    for device in devices:
        values = device.get("_custom_field_data") or {}
        row = {
            "device_name": device.get("name"),
            "location": device.get("location_path") or None,
            "role": _named(device.get("role")),
            "status": _named(device.get("status")),
            "platform": _named(device.get("platform")),
            "device_type": (device.get("device_type") or {}).get("model"),
            "tenant": _named(device.get("tenant")),
            "serial": device.get("serial") or None,
            "primary_ip4": (device.get("primary_ip4") or {}).get("address"),
        }
        custom = {
            f"{CUSTOM_PREFIX}{f['key']}": _value(str(f.get("type")), values.get(f["key"]))
            for f in custom_fields
        }
        rows.append(row | custom)
    return rows


def _named(value: Any) -> str | None:
    return (value or {}).get("name")


def _value(kind: str, value: Any) -> Any:
    """One stored value in the shape its field type needs; anything empty or unreadable is
    ``None``."""
    if value is None or value == "" or value == []:
        return None
    if kind == "integer":
        return _integer(value)
    if kind == "boolean":
        if isinstance(value, str):
            return {"true": True, "false": False}.get(value.strip().casefold())
        return value if isinstance(value, bool) else None
    if kind != "json" and isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return json.dumps(value) if isinstance(value, (dict, list)) else str(value)


def _integer(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip()
    return int(text) if text.lstrip("-").isdigit() else None


def unreadable_fields(
    devices: Sequence[Mapping[str, Any]], custom_fields: Sequence[Mapping[str, Any]]
) -> list[str]:
    """The ``cf_`` names with a stored value that does not fit the field's type."""
    found = []
    for field in custom_fields:
        kind, key = str(field.get("type")), field["key"]
        for device in devices:
            stored = (device.get("_custom_field_data") or {}).get(key)
            if stored not in (None, "", []) and _value(kind, stored) is None:
                found.append(f"{CUSTOM_PREFIX}{key}")
                break
    return found

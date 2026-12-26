"""The dataset ``devices``: one row per inventory device, with every custom field Nautobot
defines for devices, device types and locations (GENERIC_QUERY.md §66.16, §66.22). The fields are
built from the definitions, so a new custom field needs no code."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from services.datasets.definition import ITEMS_SUFFIX, DatasetDef, FieldDef
from services.datasets.device_custom_fields import (
    CustomFields,
    Locations,
    custom_field_defs,
    custom_values,
    integer,
)

MAX_ROWS = 5000
NAUTOBOT_READ = "sources.nautobot:read"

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
    FieldDef(
        "rack",
        "string",
        "Name of the rack the device is mounted in. Rack names can repeat between locations, "
        "so read or group it together with location.",
        "inventory",
    ),
    FieldDef(
        "position",
        "number",
        "Rack unit the device is mounted at (its lowest unit). Empty if it is in no unit.",
        "inventory",
    ),
    FieldDef("face", "string", "Side of the rack: front or rear.", "inventory"),
    FieldDef("manufacturer", "string", "Manufacturer of the device type.", "inventory"),
    FieldDef(
        "tags",
        "string",
        "All tags of the device; filter with eq or in, which match one whole tag name.",
        "inventory",
        multi=True,
    ),
    FieldDef("asset_tag", "string", "Asset tag.", "addresses"),
    FieldDef("primary_ip6", "string", "Primary IPv6 address with its mask.", "addresses"),
)
# Device ``comments`` are left out on purpose: free text that is never shared with the model.
# Read from Nautobot only when a query uses one of them (asset_tag is always listed).
DETAIL_FIELDS = frozenset({"rack", "position", "face", "manufacturer", "tags", "primary_ip6"})

# What is known without reading Nautobot: enough to check the base rights and to list it.
DEVICES = DatasetDef(
    name="devices",
    label="Inventory devices",
    description=(
        "One row per inventory device: location, rack and position, role, status, tenant, device "
        "type, manufacturer, tags and every custom field (for example an end of support date). "
        "Custom fields of the device, its device type and its location are separate columns. "
        "Documented values, not live state."
    ),
    base_permissions=frozenset({NAUTOBOT_READ}),
    base_sharing=frozenset({"inventory"}),
    max_rows=MAX_ROWS,
    fields=_STANDARD,
)


def devices_dataset(
    custom_fields: Sequence[Mapping[str, Any]],
    *,
    device_type: Sequence[Mapping[str, Any]] = (),
    location: Sequence[Mapping[str, Any]] = (),
) -> DatasetDef:
    custom = CustomFields(custom_fields, device_type, location)
    return DatasetDef(
        name=DEVICES.name,
        label=DEVICES.label,
        description=DEVICES.description,
        base_permissions=DEVICES.base_permissions,
        base_sharing=DEVICES.base_sharing,
        max_rows=MAX_ROWS,
        fields=(*_STANDARD, *custom_field_defs(custom)),
    )


def build_device_rows(
    devices: Sequence[Mapping[str, Any]],
    custom_fields: Sequence[Mapping[str, Any]],
    *,
    device_type: Sequence[Mapping[str, Any]] = (),
    location: Sequence[Mapping[str, Any]] = (),
    locations: Locations | None = None,
) -> list[dict[str, Any]]:
    """``devices`` are Nautobot rows with ``location_path`` and ``_custom_field_data``;
    ``locations`` are all locations by id, for the values of location custom fields."""
    custom = CustomFields(custom_fields, device_type, location)
    rows = []
    for device in devices:
        tags = sorted(t["name"] for t in device.get("tags") or [])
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
            "rack": _named(device.get("rack")),
            "position": integer(device.get("position")),
            "face": str(device.get("face") or "").lower() or None,
            "manufacturer": _named((device.get("device_type") or {}).get("manufacturer")),
            "tags": ", ".join(tags) or None,
            f"tags{ITEMS_SUFFIX}": tags,
            "asset_tag": device.get("asset_tag") or None,
            "primary_ip6": (device.get("primary_ip6") or {}).get("address"),
        }
        rows.append(row | custom_values(device, custom, locations or {}))
    return rows


def _named(value: Any) -> str | None:
    return (value or {}).get("name")

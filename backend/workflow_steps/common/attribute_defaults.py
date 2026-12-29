"""Normalize and merge default values into a device's ``nautobot`` attribute bag.

Used by the ``set-default-attributes`` step to seed values that ``{nautobot.origin}``
(``workflow_steps/common/value_expression.py``) can later resolve, without ever
calling the live Nautobot API. Both configuration modes (manual panel, git YAML)
converge on the same flat ``{role, status, ..., custom_fields, interfaces}`` shape via
``normalize_defaults_block`` before being merged with ``merge_nautobot_defaults``.
"""

from __future__ import annotations

import copy
from typing import Any

from workflow_steps.common.attribute_expression import clean_string_list

NAMED_REFERENCE_KEYS = ("role", "status", "location", "platform", "secrets_group", "rack", "tenant")
SCALAR_KEYS = ("software_version", "serial", "asset_tag", "face", "position", "interface_type")
# Not a bag key: it sets ``type`` on the bag's interfaces (``_apply_default_interface_type``).
_INTERFACE_TYPE_KEY = "interface_type"


def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict)):
        return len(value) == 0
    return False


def _merge_interfaces(existing: Any, defaults: Any, *, overwrite: bool) -> list[Any]:
    existing_list = existing if isinstance(existing, list) else []
    if not isinstance(defaults, list):
        return existing_list

    by_name: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for item in existing_list:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name or name in by_name:
            continue
        by_name[name] = dict(item)
        order.append(name)

    for item in defaults:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        if name in by_name:
            if overwrite:
                by_name[name] = copy.deepcopy(item)
            continue
        by_name[name] = copy.deepcopy(item)
        order.append(name)

    return [by_name[name] for name in order]


def _apply_default_interface_type(
    interfaces: Any, interface_type: Any, *, overwrite: bool
) -> list[Any]:
    """Return ``interfaces`` with ``type`` set on every interface that has none.

    Only ``type`` is touched. ``overwrite=True`` also replaces an existing type.
    """
    if not isinstance(interfaces, list):
        return []
    default = str(interface_type).strip() if interface_type is not None else ""
    if not default:
        return interfaces
    result: list[Any] = []
    for item in interfaces:
        if isinstance(item, dict) and (overwrite or _is_empty(item.get("type"))):
            result.append({**item, "type": default})
        else:
            result.append(item)
    return result


def _merge_custom_fields(existing: Any, defaults: Any, *, overwrite: bool) -> dict[str, Any]:
    merged = dict(existing) if isinstance(existing, dict) else {}
    if not isinstance(defaults, dict):
        return merged
    for key, value in defaults.items():
        if overwrite or _is_empty(merged.get(key)):
            # Copy: a multi-select list must not be shared between devices.
            merged[key] = copy.deepcopy(value)
    return merged


def merge_nautobot_defaults(
    existing: dict[str, Any] | None,
    defaults: dict[str, Any] | None,
    *,
    overwrite: bool,
) -> dict[str, Any]:
    """Recursively merge ``defaults`` into ``existing`` (a ``nautobot`` attribute bag).

    ``overwrite=False`` only fills in keys that are missing/``None``/empty on
    ``existing``; ``overwrite=True`` always applies the default. ``interfaces`` is
    matched by ``name`` (skip-or-replace-whole — never merged field-by-field within one
    interface); ``custom_fields`` is merged per key with the same overwrite/skip rule.
    ``interface_type`` is not stored: it fills ``type`` on every interface that has none (all of
    them with ``overwrite``). Any other nested dict (e.g. ``device_type``) is merged key-by-key
    recursively, so a partial default (only ``manufacturer.name``, no ``model``) leaves the rest
    alone.
    """
    merged: dict[str, Any] = dict(existing) if isinstance(existing, dict) else {}
    if not defaults:
        return merged

    for key, default_value in defaults.items():
        if key == _INTERFACE_TYPE_KEY:
            continue  # applied after the loop, once the interface list is final
        if key == "interfaces":
            merged[key] = _merge_interfaces(merged.get(key), default_value, overwrite=overwrite)
            continue
        if key == "custom_fields":
            merged[key] = _merge_custom_fields(merged.get(key), default_value, overwrite=overwrite)
            continue

        current = merged.get(key)
        if isinstance(current, dict) and isinstance(default_value, dict):
            merged[key] = merge_nautobot_defaults(current, default_value, overwrite=overwrite)
            continue

        if overwrite or _is_empty(current):
            # Copy: the same defaults block is merged into every device's bag.
            merged[key] = copy.deepcopy(default_value)

    if _INTERFACE_TYPE_KEY in defaults and isinstance(merged.get("interfaces"), list):
        merged["interfaces"] = _apply_default_interface_type(
            merged["interfaces"], defaults[_INTERFACE_TYPE_KEY], overwrite=overwrite
        )

    return merged


def _named_reference_default(value: Any) -> dict[str, Any] | None:
    if isinstance(value, dict):
        name = str(value.get("name") or "").strip()
        return {"name": name} if name else (value or None)
    text = str(value).strip() if value is not None else ""
    return {"name": text} if text else None


def _tags_default(value: Any) -> list[str] | None:
    if isinstance(value, list):
        return clean_string_list(value) or None
    text = str(value).strip() if value is not None else ""
    if not text:
        return None
    tags = [part.strip() for part in text.replace(";", ",").split(",") if part.strip()]
    return tags or None


def _custom_field_default(value: Any) -> Any:
    """One default value with its type kept; ``None`` when empty.

    Only a list of strings (a multi-select) is tidied. A JSON array or object stays as written.
    """
    if value is None:
        return None
    if isinstance(value, list):
        if all(isinstance(item, str) for item in value):
            return clean_string_list(value) or None
        return value
    if isinstance(value, (bool, int, float, dict)):
        return None if value == {} else value
    # Text, and YAML types without a JSON form such as dates.
    return str(value).strip() or None


def _custom_fields_default(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    return {
        key: normalized
        for name, field_value in value.items()
        if (key := str(name).strip())
        and (normalized := _custom_field_default(field_value)) is not None
    }


def _device_type_default(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    result: dict[str, Any] = {}
    model = str(value.get("model") or "").strip()
    if model:
        result["model"] = model
    manufacturer = value.get("manufacturer")
    if isinstance(manufacturer, dict):
        name = str(manufacturer.get("name") or "").strip()
        if name:
            result["manufacturer"] = {"name": name}
    elif manufacturer is not None and str(manufacturer).strip():
        result["manufacturer"] = {"name": str(manufacturer).strip()}
    return result or None


def _interface_status_default(value: Any) -> dict[str, Any] | None:
    if isinstance(value, dict):
        name = str(value.get("name") or "").strip()
        return {"name": name} if name else None
    text = str(value).strip() if value is not None else ""
    return {"name": text} if text else None


def _interface_ip_addresses_default(value: Any) -> list[dict[str, Any]]:
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, list):
        return []
    result: list[dict[str, Any]] = []
    for item in items:
        if isinstance(item, dict):
            address = str(item.get("address") or "").strip()
        else:
            address = str(item).strip()
        if address:
            result.append({"address": address})
    return result


def _normalize_interface_default(raw: dict[str, Any]) -> dict[str, Any] | None:
    name = str(raw.get("name") or "").strip()
    if not name:
        return None
    entry: dict[str, Any] = {"name": name}

    iface_type = str(raw.get("type") or "").strip()
    if iface_type:
        entry["type"] = iface_type

    description = str(raw.get("description") or "").strip()
    if description:
        entry["description"] = description

    status = _interface_status_default(raw.get("status"))
    if status:
        entry["status"] = status

    ip_addresses = _interface_ip_addresses_default(raw.get("ip_addresses"))
    if ip_addresses:
        entry["ip_addresses"] = ip_addresses

    return entry


def normalize_defaults_block(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize a flat ``{role, status, ..., custom_fields, interfaces}`` mapping —
    from either a parsed git YAML ``devices:`` block or the manual config panel — into
    the nested shape expected in ``attribute_bags["nautobot"]``."""
    if not isinstance(raw, dict):
        return {}

    defaults: dict[str, Any] = {}

    for key in NAMED_REFERENCE_KEYS:
        if key in raw:
            value = _named_reference_default(raw[key])
            if value:
                defaults[key] = value

    if "tags" in raw:
        tags = _tags_default(raw["tags"])
        if tags:
            defaults["tags"] = tags

    if "device_type" in raw:
        device_type = _device_type_default(raw["device_type"])
        if device_type:
            defaults["device_type"] = device_type

    for key in SCALAR_KEYS:
        if key in raw and raw[key] is not None:
            text = str(raw[key]).strip()
            if text:
                defaults[key] = text

    custom_fields = _custom_fields_default(raw.get("custom_fields"))
    if custom_fields:
        defaults["custom_fields"] = custom_fields

    interfaces = raw.get("interfaces")
    if isinstance(interfaces, list):
        normalized = [
            entry
            for item in interfaces
            if isinstance(item, dict) and (entry := _normalize_interface_default(item)) is not None
        ]
        if normalized:
            defaults["interfaces"] = normalized

    return defaults

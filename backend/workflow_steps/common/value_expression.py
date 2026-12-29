"""Update-nautobot-device fields: map the nautobot bag to fields, and resolve the field value
expressions against the device context."""

from __future__ import annotations

import copy
import re
from typing import Any

from models.workflow_context import DeviceContext
from services.workflow_context.attribute_path import (
    AttributeState,
    resolve_device_attribute_state,
    resolve_device_value,
)
from services.workflow_context.secret_fields import REDACTED_PLACEHOLDER, contains_sealed_secret
from workflow_steps.common.attribute_expression import (
    BRACE_EXPRESSION,
    resolve_path_value,
    stringify_resolved,
)
from workflow_steps.common.interface_values import strip_empty

# --- the nautobot bag as update-nautobot-device fields (W2-10: was nautobot_update_fields.py) ---

_NAMED_REFERENCE_FIELDS = frozenset(
    {"location", "role", "status", "platform", "secrets_group", "rack", "tenant"}
)
_DEVICE_TYPE_FIELD = "device_type"


def _named_reference_value(value: Any) -> str | None:
    if isinstance(value, dict):
        for key in ("name", "id"):
            candidate = strip_empty(value.get(key))
            if candidate is not None:
                return str(candidate)
        return None
    cleaned = strip_empty(value)
    return str(cleaned) if cleaned is not None else None


def _device_type_value(value: Any) -> str | None:
    if isinstance(value, dict):
        for key in ("model", "name", "id"):
            candidate = strip_empty(value.get(key))
            if candidate is not None:
                return str(candidate)
        return None
    cleaned = strip_empty(value)
    return str(cleaned) if cleaned is not None else None


def _primary_ip4_value(value: Any) -> str | None:
    if isinstance(value, dict):
        for key in ("address", "host"):
            candidate = strip_empty(value.get(key))
            if candidate is not None:
                return str(candidate)
        return None
    cleaned = strip_empty(value)
    return str(cleaned) if cleaned is not None else None


def _tags_value(value: Any) -> list[str] | str | None:
    if isinstance(value, str):
        cleaned = strip_empty(value)
        return cleaned
    if not isinstance(value, list):
        return None
    tags: list[str] = []
    for item in value:
        if isinstance(item, str):
            cleaned = strip_empty(item)
            if cleaned:
                tags.append(str(cleaned))
            continue
        if isinstance(item, dict):
            cleaned = _named_reference_value(item)
            if cleaned:
                tags.append(cleaned)
    return tags or None


def _custom_field_value(name: str, value: Any) -> Any:
    """One custom field value with the type it has, or ``None`` when there is nothing to send.

    Booleans, numbers, lists (multi-select, JSON arrays) and JSON objects are not turned into
    text: Nautobot would reject them, or store the text as the value of a JSON field.
    """
    if contains_sealed_secret(value):
        raise ValueError(f"field {name!r} points to a secret, which this step does not copy")
    if value is None or (isinstance(value, str) and not value.strip()) or value == []:
        return None
    return copy.deepcopy(value)


def _custom_fields_value(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict) or not value:
        return None
    cleaned = {
        str(key): normalized
        for key, item in value.items()
        if str(key).strip() and (normalized := _custom_field_value(str(key), item)) is not None
    }
    return cleaned or None


def _scalar_value(value: Any) -> str | None:
    cleaned = strip_empty(value)
    return str(cleaned) if cleaned is not None else None


# The fields of an update-nautobot-device spec, in the order payloads are built and reported.
DEVICE_FIELD_KEYS: tuple[str, ...] = (
    "name",
    "location",
    "serial",
    "role",
    "status",
    "device_type",
    "platform",
    "secrets_group",
    "tenant",
    "software_version",
    "asset_tag",
    "tags",
    "custom_fields",
    "primary_ip4",
    "rack",
    "position",
    "face",
)


def extract_update_fields_from_nautobot_bag(bag: dict[str, Any]) -> dict[str, Any]:
    """Extract flat update-nautobot-device fields from a nautobot attribute bag."""
    if not isinstance(bag, dict) or not bag:
        return {}

    update_data: dict[str, Any] = {}

    for key in DEVICE_FIELD_KEYS:
        if key not in bag:
            continue

        value = bag[key]
        if key in _NAMED_REFERENCE_FIELDS:
            normalized = _named_reference_value(value)
        elif key == _DEVICE_TYPE_FIELD:
            normalized = _device_type_value(value)
        elif key == "primary_ip4":
            normalized = _primary_ip4_value(value)
        elif key == "tags":
            normalized = _tags_value(value)
        elif key == "custom_fields":
            normalized = _custom_fields_value(value)
        else:
            normalized = _scalar_value(value)

        if normalized is not None:
            update_data[key] = normalized

    return update_data


def normalize_field_spec(raw: Any) -> tuple[bool, str]:
    """Return (enabled, value_expression) from config field data."""
    if isinstance(raw, dict):
        enabled = bool(raw.get("enabled"))
        value = str(raw.get("value") or "")
        return enabled, value

    if isinstance(raw, list):
        cleaned = [str(item).strip() for item in raw if str(item).strip()]
        if cleaned:
            return True, ", ".join(cleaned)
        return False, ""

    if isinstance(raw, str):
        stripped = raw.strip()
        if stripped:
            return True, stripped
        return False, ""

    return False, ""


def config_has_enabled_update_fields(raw_fields: Any) -> bool:
    """Return True when update_fields contains at least one enabled entry."""
    if not isinstance(raw_fields, dict):
        return False

    for key, raw in raw_fields.items():
        if key == "custom_fields":
            if not isinstance(raw, dict):
                continue
            for cf_raw in raw.values():
                enabled, _ = normalize_field_spec(cf_raw)
                if enabled:
                    return True
            continue

        if key not in DEVICE_FIELD_KEYS:
            continue
        enabled, _ = normalize_field_spec(raw)
        if enabled:
            return True
    return False


def _resolve_nautobot_origin(
    device: DeviceContext,
    field_key: str,
    *,
    custom_field_name: str | None = None,
) -> str | None:
    bag = device.attribute_bags.get("nautobot")
    if not isinstance(bag, dict) or not bag:
        return None

    if custom_field_name is not None:
        custom_fields = bag.get("custom_fields")
        if not isinstance(custom_fields, dict):
            return None
        return stringify_resolved(custom_fields.get(custom_field_name))

    if field_key not in bag:
        return None

    extracted = extract_update_fields_from_nautobot_bag({field_key: bag[field_key]})
    value = extracted.get(field_key)
    if value is None:
        return None
    if isinstance(value, list):
        return ", ".join(str(item) for item in value if str(item).strip()) or None
    if isinstance(value, dict):
        return None
    return str(value).strip() or None


def resolve_update_field_expression(
    *,
    device: DeviceContext,
    field_key: str,
    raw_value: str,
    run_id: str | None = None,
    custom_field_name: str | None = None,
    reveal_secrets: bool,
) -> str | None:
    """Resolve a field value expression for one device.

    ``reveal_secrets`` has no default: ``False`` makes a sealed secret resolve to
    ``REDACTED_PLACEHOLDER`` instead of its cleartext (a step that copies the value elsewhere passes
    it and refuses the placeholder); ``True`` is only for a value that goes straight to the system
    that owns the secret (the ISE TACACS key).
    """
    expression = raw_value.strip()
    if not expression:
        return None

    match = BRACE_EXPRESSION.match(expression)
    if not match:
        return expression

    path = match.group("path").strip()
    default_value = match.group("default")

    if path == "nautobot.origin":
        resolved = _resolve_nautobot_origin(
            device,
            field_key,
            custom_field_name=custom_field_name,
        )
    else:
        resolved = resolve_path_value(device, path, run_id=run_id, reveal_secrets=reveal_secrets)

    if resolved is not None:
        return resolved
    if default_value is not None:
        return default_value
    return None


def resolve_expression_if_present(
    *,
    device: DeviceContext,
    raw_value: str,
) -> tuple[bool, str]:
    """Resolve a fixed value or ``{path}`` expression, telling "empty" from "missing".

    Returns ``(found, value)``. A fixed value is always found. For a ``{path}``
    expression the attribute must *exist*: a key holding an empty string is
    found with ``value == ""`` (a deliberate blank), whereas a missing key, a
    ``null`` value or a non-scalar value is not found — unless the expression
    carries ``| default('...')``, which is then used.
    """
    expression = raw_value.strip()
    match = BRACE_EXPRESSION.match(expression)
    if not match:
        return True, expression

    path = match.group("path").strip()
    state, text = resolve_device_attribute_state(device, path)
    if state is AttributeState.EMPTY:
        return True, ""
    if state is AttributeState.PRESENT and text is not None:
        return True, text
    default_value = match.group("default")
    if default_value is not None:
        return True, default_value
    return False, ""


_TEMPLATE_TOKEN = re.compile(r"\{[^{}]*\}")


def resolve_template_if_present(
    *,
    device: DeviceContext,
    raw_value: str,
) -> tuple[str | None, str | None]:
    """Resolve every ``{path}`` inside *raw_value* and substitute it in place.

    Supports chains and mixed text such as ``{custom.one}#{custom.two}`` or
    ``Location#All Locations#{custom.site}``. Each token follows
    ``resolve_expression_if_present``: a blank value is substituted as ``""``,
    a missing path (without ``| default('...')``) is not resolvable.

    Returns ``(value, None)`` on success, or ``(None, token)`` naming the first
    token that did not resolve. A value with no ``{...}`` is returned unchanged.
    """
    missing: str | None = None

    def _substitute(token: re.Match[str]) -> str:
        nonlocal missing
        found, value = resolve_expression_if_present(device=device, raw_value=token.group(0))
        if not found and missing is None:
            missing = token.group(0)
        return value

    resolved = _TEMPLATE_TOKEN.sub(_substitute, raw_value.strip())
    if missing is not None:
        return None, missing
    return resolved, None


def _parse_tags_value(raw: str) -> list[str] | str | None:
    cleaned = raw.strip()
    if not cleaned:
        return None
    if "," in cleaned or ";" in cleaned or "\n" in cleaned:
        tags = [
            item.strip()
            for part in cleaned.replace(";", ",").replace("\n", ",").split(",")
            for item in [part.strip()]
            if item
        ]
        return tags or None
    return cleaned


def _resolve_without_secrets(
    *,
    device: DeviceContext,
    field_key: str,
    label: str,
    raw_value: str,
    run_id: str | None,
    custom_field_name: str | None = None,
) -> str | None:
    """Resolve one field expression; a sealed secret is refused, never copied to Nautobot."""
    resolved = resolve_update_field_expression(
        device=device,
        field_key=field_key,
        raw_value=raw_value,
        run_id=run_id,
        custom_field_name=custom_field_name,
        reveal_secrets=False,
    )
    if resolved == REDACTED_PLACEHOLDER:
        # The expression and the value are not echoed: they can come from a secret.
        raise ValueError(f"field {label!r} points to a secret, which this step does not copy")
    return resolved


_CUSTOM_FIELD_PATH = "nautobot.custom_fields."
_DEVICE_TYPE_CUSTOM_FIELD_PATH = "nautobot.device_type.custom_fields."


def _custom_field_source(device: DeviceContext, name: str, path: str) -> Any:
    """The stored custom field value behind ``path`` (of the device or of its device type)."""
    holder: Any = device.attribute_bags.get("nautobot", {})
    if path.startswith(_DEVICE_TYPE_CUSTOM_FIELD_PATH):
        holder = holder.get("device_type")
        key = path.removeprefix(_DEVICE_TYPE_CUSTOM_FIELD_PATH)
    else:
        key = name if path == "nautobot.origin" else path.removeprefix(_CUSTOM_FIELD_PATH)
    custom_fields = holder.get("custom_fields") if isinstance(holder, dict) else None
    return custom_fields.get(key) if isinstance(custom_fields, dict) else None


def _resolve_custom_field(
    *, device: DeviceContext, name: str, expression: str, run_id: str | None
) -> Any:
    """Resolve one custom field expression.

    Expressions resolve to text. A value taken from a Nautobot custom field is the exception:
    ``{nautobot.origin}`` keeps its type, and ``{nautobot.custom_fields.x}`` keeps a list.
    A list from any other path fails the device rather than being left out.
    """
    match = BRACE_EXPRESSION.match(expression.strip())
    path = match.group("path").strip() if match else ""
    if path == "nautobot.origin" or path.startswith(
        (_CUSTOM_FIELD_PATH, _DEVICE_TYPE_CUSTOM_FIELD_PATH)
    ):
        value = _custom_field_source(device, name, path)
        if path == "nautobot.origin" or isinstance(value, list):
            native = _custom_field_value(name, value)
            if native is not None:
                return native
    elif match and match.group("default") is None:
        value = resolve_device_value(device, path, run_id=run_id)
        if isinstance(value, list) and len(value) > 1:
            raise ValueError(
                f"field {name!r} resolves to a list; only a Nautobot custom field passes one on"
            )
    return _resolve_without_secrets(
        device=device,
        field_key="custom_fields",
        label=name,
        raw_value=expression,
        run_id=run_id,
        custom_field_name=name,
    )


def build_resolved_update_data(
    *,
    device: DeviceContext,
    raw_fields: dict[str, Any],
    run_id: str | None = None,
) -> dict[str, Any]:
    """Build the Nautobot update payload for one device from enabled field specs.

    A field whose expression resolves to a sealed secret raises ``ValueError`` (the device
    fails): the value would be written in cleartext to Nautobot.
    """
    update_data: dict[str, Any] = {}

    for key in DEVICE_FIELD_KEYS:
        if key == "custom_fields":
            continue
        enabled, value_expr = normalize_field_spec(raw_fields.get(key))
        if not enabled:
            continue

        resolved = _resolve_without_secrets(
            device=device, field_key=key, label=key, raw_value=value_expr, run_id=run_id
        )
        if resolved is None:
            continue

        if key == "tags":
            parsed_tags = _parse_tags_value(resolved)
            if parsed_tags is not None:
                update_data[key] = parsed_tags
            continue

        update_data[key] = resolved

    raw_custom_fields = raw_fields.get("custom_fields")
    if isinstance(raw_custom_fields, dict):
        custom_fields: dict[str, Any] = {}
        for cf_name, cf_raw in raw_custom_fields.items():
            name = str(cf_name).strip()
            if not name:
                continue
            enabled, value_expr = normalize_field_spec(cf_raw)
            if not enabled:
                continue
            resolved = _resolve_custom_field(
                device=device, name=name, expression=value_expr, run_id=run_id
            )
            if resolved is not None:
                custom_fields[name] = resolved
        if custom_fields:
            update_data["custom_fields"] = custom_fields

    return update_data

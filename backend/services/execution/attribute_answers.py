"""What an ``attributes`` run input (the "Ask at run" answers) may hold.

The value is written onto the devices, stored on runs and schedules and walked recursively by
the redaction, so it is checked here before anything else looks at it.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from models.workflows import ATTRIBUTE_ANSWER_KEYS
from services.nautobot.common.validators import is_valid_uuid
from services.workflow_context.secret_fields import REDACTED_PLACEHOLDER, contains_sealed_secret

MAX_ANSWER_DEPTH = 10
MAX_ANSWER_BYTES = 64 * 1024

_NAMED_KEYS = ("role", "status", "location", "platform", "secrets_group", "rack", "tenant")
_TEXT_KEYS = ("software_version", "serial", "asset_tag", "face", "position", "interface_type")


def _walk(value: Any):
    """Every ``(node, depth)``, without recursion: the input may be nested arbitrarily deep."""
    stack = [(value, 1)]
    while stack:
        node, depth = stack.pop()
        yield node, depth
        if depth > MAX_ANSWER_DEPTH:
            continue
        children = node.values() if isinstance(node, dict) else node
        if isinstance(node, (dict, list)):
            stack.extend((child, depth + 1) for child in children)


def _is_name(value: Any) -> bool:
    """Text that names an object. An id is refused: it would skip the lookup by name, which
    is limited to the right object type."""
    return value is None or (isinstance(value, str) and not is_valid_uuid(value.strip()))


def _is_text(value: Any) -> bool:
    return value is None or (isinstance(value, (str, int, float)) and not isinstance(value, bool))


def _is_tags(value: Any) -> bool:
    if value is None:
        return True
    return isinstance(value, list) and all(isinstance(t, str) and _is_name(t) for t in value)


def _is_device_type(value: Any) -> bool:
    if value is None:
        return True
    if not isinstance(value, dict) or not set(value) <= {"model", "manufacturer"}:
        return False
    manufacturer = value.get("manufacturer")
    if manufacturer is not None and not (
        isinstance(manufacturer, dict) and set(manufacturer) <= {"name"}
    ):
        return False
    return _is_name(value.get("model")) and _is_name((manufacturer or {}).get("name"))


_CHECKS: dict[str, tuple[Callable[[Any], bool], str]] = {
    **dict.fromkeys(_NAMED_KEYS, (_is_name, "a name (not an id)")),
    **dict.fromkeys(_TEXT_KEYS, (_is_text, "text")),
    "tags": (_is_tags, "a list of tag names"),
    "device_type": (_is_device_type, "{model, manufacturer: {name}}, by name"),
    "custom_fields": (lambda value: isinstance(value, dict), "a mapping"),
}


def answer_problem(value: Any) -> str | None:
    """Why ``value`` is not an acceptable set of answers, or ``None``. Names no value."""
    if not isinstance(value, dict) or not set(value) <= ATTRIBUTE_ANSWER_KEYS:
        return "expected a mapping of attribute values"
    for node, depth in _walk(value):
        if depth > MAX_ANSWER_DEPTH:
            return "nested too deeply"
        if node == REDACTED_PLACEHOLDER:
            return "holds the redaction placeholder; enter that value again"
    if len(json.dumps(value, default=str)) > MAX_ANSWER_BYTES:
        return "too large"
    if contains_sealed_secret(value):
        return "a secret cannot be an attribute value"
    for key, item in value.items():
        check, expected = _CHECKS[key]
        if not check(item):
            return f"{key} must be {expected}"
    return None


def restore_redacted(supplied: Any, stored: Any, depth: int = 1) -> Any:
    """``supplied`` with every echoed redaction placeholder replaced by the stored value."""
    if supplied == REDACTED_PLACEHOLDER:
        return supplied if stored is None else stored
    if depth > MAX_ANSWER_DEPTH:
        return supplied
    if isinstance(supplied, dict):
        old = stored if isinstance(stored, dict) else {}
        return {k: restore_redacted(v, old.get(k), depth + 1) for k, v in supplied.items()}
    if isinstance(supplied, list):
        old_items = stored if isinstance(stored, list) else []
        return [
            restore_redacted(v, old_items[i] if i < len(old_items) else None, depth + 1)
            for i, v in enumerate(supplied)
        ]
    return supplied

"""The answers to a node's "Ask at run" fields, given when the run was started.

They arrive as the run input named after the node, in the shape of the git YAML ``devices:``
block. The canvas decides what may be answered: anything the node does not ask is ignored.
"""

from __future__ import annotations

import logging
from typing import Any

from workflow_steps.common.attribute_defaults import merge_nautobot_defaults

logger = logging.getLogger(__name__)

_CUSTOM_FIELDS = "custom_fields"
_DEVICE_TYPE = "device_type"
_DEVICE_TYPE_HALVES = ("model", "manufacturer")
# Merged entry by entry; every other answered key replaces the bag's value as a whole, so that
# no ``id`` of the old object stays next to the new name.
_MERGED_KEYS = frozenset({_CUSTOM_FIELDS, "interfaces"})


def _is_asked(spec: Any) -> bool:
    return isinstance(spec, dict) and bool(spec.get("enabled")) and spec.get("ask") is True


def _is_blank(value: Any) -> bool:
    if isinstance(value, str):
        return not value.strip()
    return value is None or value in ([], {})


def _take(
    answers: dict[str, Any], specs: dict[str, Any], saved: dict[str, Any], *, node_id: str
) -> dict[str, Any]:
    """The non-blank answers to asked fields; removes every answered field from ``saved``."""
    taken: dict[str, Any] = {}
    for name, value in answers.items():
        if not _is_asked(specs.get(name)):
            logger.warning("node %s does not ask for %r; the answer is ignored", node_id, name)
            continue
        saved.pop(name, None)
        if not _is_blank(value):
            taken[name] = value
    return taken


def split_run_answers(
    *, attributes: dict[str, Any], run_inputs: Any, node_id: str, saved: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(saved values still to apply, answered values)``.

    A blank answer drops the saved value too: the device is left as it is.
    """
    answers = run_inputs.get(node_id) if isinstance(run_inputs, dict) else None
    if not isinstance(answers, dict):
        return saved, {}

    remaining = dict(saved)
    plain = {key: value for key, value in answers.items() if key != _CUSTOM_FIELDS}
    answered = _take(plain, attributes, remaining, node_id=node_id)

    field_answers = answers.get(_CUSTOM_FIELDS)
    field_specs = attributes.get(_CUSTOM_FIELDS)
    if isinstance(field_answers, dict):
        remaining_fields = dict(remaining.pop(_CUSTOM_FIELDS, {}))
        taken = _take(
            field_answers,
            field_specs if isinstance(field_specs, dict) else {},
            remaining_fields,
            node_id=node_id,
        )
        if remaining_fields:
            remaining[_CUSTOM_FIELDS] = remaining_fields
        if taken:
            answered[_CUSTOM_FIELDS] = taken
    return remaining, answered


def apply_run_answers(bag: dict[str, Any], answers: dict[str, Any]) -> dict[str, Any]:
    """``bag`` with the (normalised) answers written over it, whatever Overwrite says."""
    if not answers:
        return bag
    kept = {k: v for k, v in bag.items() if k not in answers or k in _MERGED_KEYS}
    old_type = bag.get(_DEVICE_TYPE)
    if _DEVICE_TYPE in answers and isinstance(old_type, dict):
        # A half left blank keeps what the device has; the old ``id`` goes either way.
        kept[_DEVICE_TYPE] = {
            half: old_type[half]
            for half in _DEVICE_TYPE_HALVES
            if half in old_type and half not in answers[_DEVICE_TYPE]
        }
    return merge_nautobot_defaults(kept, answers, overwrite=True)

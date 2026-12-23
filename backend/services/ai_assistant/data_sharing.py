"""Opt-in data sharing (doc/ai_integration/AI_ASSISTANT.md §4).

Anything derived from devices or runs reaches the model only if the user switched the matching
class on. The check lives in the tool layer, not the UI: a tool asks the policy before it puts a
class B/C value in its result, and substitutes a ``not_shared`` marker otherwise so the model can
tell the user what to enable instead of failing silently.

Class B (inventory data) is split: device basics are the base switch, and three categories that
are more likely to carry sensitive values (addresses and serials, custom fields, config context)
each need their own switch **on top of** the base one.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final, Literal

logger = logging.getLogger(__name__)


class DataClass(StrEnum):
    INVENTORY = "inventory_data"  # class B: device names, basic attributes, inventories
    ADDRESSES = "device_addresses"  # class B: IP addresses, serials, asset tags, interfaces
    CUSTOM_FIELDS = "custom_fields"  # class B
    CONFIG_CONTEXT = "config_context"  # class B
    CONTENT = "content_data"  # class C: command output, configs, errors, run logs
    REPORT_DATA = "report_data"  # class C-like: values collected by Store for Report steps


_SETTING_FOR: dict[DataClass, str] = {
    DataClass.INVENTORY: "Inventory and device attributes",
    DataClass.ADDRESSES: "Addresses and serial numbers",
    DataClass.CUSTOM_FIELDS: "Custom fields",
    DataClass.CONFIG_CONTEXT: "Config context",
    DataClass.CONTENT: "Run and device content",
    DataClass.REPORT_DATA: "Report data",
}


@dataclass(frozen=True)
class SharingPolicy:
    """What the calling user has opted in to. The default shares nothing."""

    inventory: bool = False
    addresses: bool = False
    custom_fields: bool = False
    config_context: bool = False
    content: bool = False
    report_data: bool = False

    def allows(self, data_class: DataClass) -> bool:
        if data_class is DataClass.REPORT_DATA:
            return self.report_data
        if data_class is DataClass.CONTENT:
            return self.content
        if data_class is DataClass.INVENTORY:
            return self.inventory
        # A category never works without the base inventory switch.
        flag = {
            DataClass.ADDRESSES: self.addresses,
            DataClass.CUSTOM_FIELDS: self.custom_fields,
            DataClass.CONFIG_CONTEXT: self.config_context,
        }[data_class]
        return self.inventory and flag

    def describe(self) -> str:
        """Short text for the system prompt."""
        parts = [
            label
            for label, on in (
                ("device basics", self.allows(DataClass.INVENTORY)),
                ("addresses and serials", self.allows(DataClass.ADDRESSES)),
                ("custom fields", self.allows(DataClass.CUSTOM_FIELDS)),
                ("config context", self.allows(DataClass.CONFIG_CONTEXT)),
                ("run and device content", self.allows(DataClass.CONTENT)),
                ("report data", self.allows(DataClass.REPORT_DATA)),
            )
            if on
        ]
        return ", ".join(parts) if parts else "nothing"


def not_shared_marker(data_class: DataClass) -> dict[str, str]:
    """A value to put where withheld data would have been."""
    return {
        "not_shared": data_class.value,
        "message": (
            f"The user has not enabled '{_SETTING_FOR[data_class]}' in the assistant settings. "
            "Tell them to enable it if you need this, or answer without it."
        ),
    }


def gated(policy: SharingPolicy, data_class: DataClass, value: Any) -> Any:
    """``value`` if the class is shared, else the not-shared marker."""
    return value if policy.allows(data_class) else not_shared_marker(data_class)


# -- field projection (H3, AT8-05 / AT11-02) ---------------------------------------------------

#: Rule of a field that is shared whatever the switches say.
ALWAYS: Final = "always"
#: Rule of a field that is never shared, on purpose (dropped without a log line).
NEVER: Final = "never"
#: What a field needs: a data class (its switch), ``ALWAYS`` or ``NEVER``.
Rule = DataClass | Literal["always", "never"]
#: Withheld field name -> its marker (``withheld_marker``).
Withheld = dict[str, dict[str, str]]

# A withheld field with one of these values is not reported: there was nothing to withhold.
_EMPTY_VALUES: tuple[Any, ...] = (None, "", (), {})


def withheld_marker(data_class: DataClass) -> dict[str, str]:
    """The value of a ``withheld_fields`` entry. Its ``not_shared`` key is what the choke point
    (``tools/base.py``) reads into ``ToolOutput.withheld``, for the panel hint and the audit
    line."""
    return {"not_shared": data_class.value}


def project_fields(
    policy: SharingPolicy,
    item: Mapping[str, Any],
    rules: Mapping[str, Rule],
    *,
    skip_empty: bool = False,
) -> tuple[dict[str, Any], Withheld]:
    """Keep the fields of ``item`` the user's switches allow; return ``(kept, withheld)``.

    - A field whose class is not shared is left out and listed in ``withheld`` with its marker.
    - A ``NEVER`` field is left out silently: there is no switch the user could turn on (D1-e).
    - A field no rule names is left out too (fail closed) and logged at debug, so a field gained
      upstream shows up in a developer's log, not in the model's answer.
    - ``skip_empty``: drop ``None`` values from ``kept`` and do not list an empty withheld field.
    """
    kept: dict[str, Any] = {}
    withheld: Withheld = {}
    unknown: list[str] = []
    for key, value in item.items():
        rule = rules.get(key)
        if rule == ALWAYS or (isinstance(rule, DataClass) and policy.allows(rule)):
            if not (skip_empty and value is None):
                kept[key] = value
        elif isinstance(rule, DataClass):
            if not (skip_empty and value in _EMPTY_VALUES):
                withheld[key] = withheld_marker(rule)
        elif rule != NEVER:
            unknown.append(str(key))
    if unknown:
        logger.debug("Fields without a sharing rule left out: %s", ", ".join(sorted(unknown)))
    return kept, withheld


# -- attribute classification -----------------------------------------------------------------

# Nautobot device attribute names by category. A name in none of these sets is never sent
# (see ``filter_nautobot_attributes``): new or unusual attributes are withheld by default.
BASIC_ATTRIBUTES = frozenset(
    {
        "id",
        "name",
        "status",
        "role",
        "platform",
        "device_type",
        "manufacturer",
        "location",
        "tags",
        "face",
        "position",
    }
)
ADDRESS_ATTRIBUTES = frozenset(
    {
        "hostname",
        "primary_ip4",
        "primary_ip6",
        "oob_ip",
        "ip_addresses",
        "interfaces",
        "serial",
        "asset_tag",
    }
)
CUSTOM_FIELD_ATTRIBUTES = frozenset({"custom_fields", "_custom_field_data", "computed_fields"})
CONFIG_CONTEXT_ATTRIBUTES = frozenset({"config_context", "local_config_context_data"})

_CATEGORY_OF: dict[str, DataClass] = {
    **dict.fromkeys(ADDRESS_ATTRIBUTES, DataClass.ADDRESSES),
    **dict.fromkeys(CUSTOM_FIELD_ATTRIBUTES, DataClass.CUSTOM_FIELDS),
    **dict.fromkeys(CONFIG_CONTEXT_ATTRIBUTES, DataClass.CONFIG_CONTEXT),
}


def attribute_class(name: str) -> DataClass | None:
    """Category an attribute needs, ``INVENTORY`` for basics, ``None`` if it is never shared."""
    if name in BASIC_ATTRIBUTES:
        return DataClass.INVENTORY
    return _CATEGORY_OF.get(name)


def filter_nautobot_attributes(
    policy: SharingPolicy, attributes: dict[str, Any]
) -> tuple[dict[str, Any], Withheld]:
    """Allow-list a Nautobot attribute bag. Returns ``(kept, withheld)``.

    ``withheld`` maps each attribute left out because its switch is off to ``withheld_marker`` of
    that class, so the choke point (``tools/base.py``) reports it in ``ToolOutput.withheld``. An
    attribute in no category is left out silently, like a ``NEVER`` field of ``project_fields``:
    no switch would release it, so it must not be reported as one.
    """
    kept: dict[str, Any] = {}
    withheld: Withheld = {}
    for name, value in attributes.items():
        needed = attribute_class(name)
        if needed is None:
            continue
        if policy.allows(needed):
            # A basic attribute can carry gated keys (``device_type.custom_fields``).
            kept[name] = _deny_by_key(policy, value) if needed is DataClass.INVENTORY else value
        else:
            withheld[name] = withheld_marker(needed)
    return kept, withheld


def _deny_by_key(policy: SharingPolicy, data: Any) -> Any:
    """Recursively replace values under address / custom-field / config-context keys."""
    if isinstance(data, dict):
        out: dict[str, Any] = {}
        for key, value in data.items():
            needed = _CATEGORY_OF.get(key) if isinstance(key, str) else None
            if needed is not None and not policy.allows(needed):
                out[key] = {"not_shared": needed.value}
            else:
                out[key] = _deny_by_key(policy, value)
        return out
    if isinstance(data, list):
        return [_deny_by_key(policy, item) for item in data]
    return data


def setting_name(data_class: DataClass) -> str:
    """The label of the user setting that releases ``data_class`` (for messages)."""
    return _SETTING_FOR[data_class]


def category_of_key(key: str) -> DataClass | None:
    """The address / custom-field / config-context class a dict key belongs to, if any."""
    return _CATEGORY_OF.get(key)


def mask_by_key(policy: SharingPolicy, data: Any) -> Any:
    """Replace values under address / custom-field / config-context keys the policy withholds."""
    return _deny_by_key(policy, data)


def mask_run_attributes(policy: SharingPolicy, bags: dict[str, Any] | None) -> dict[str, Any]:
    """Mask a device's ``attribute_bags`` for the model (S5-03).

    The Nautobot-shaped bag goes through the same allow-list as ``get_device_attributes`` (a name
    in no category is never sent). Every other bag (ISE, Catalyst Center, pyATS, run inputs, ...)
    holds arbitrary per-source keys, so it is sent as key names only unless the user turned on
    both the inventory and the content switch; then the key-based deny-list applies on top.
    """
    out: dict[str, Any] = {}
    for bag_name, bag in (bags or {}).items():
        if bag_name == "nautobot" and isinstance(bag, dict):
            kept, withheld = filter_nautobot_attributes(policy, bag)
            out[bag_name] = {**kept, **({"withheld": withheld} if withheld else {})}
        elif policy.allows(DataClass.CONTENT) and policy.allows(DataClass.INVENTORY):
            out[bag_name] = _deny_by_key(policy, bag)
        else:
            out[bag_name] = {
                "keys": sorted(str(key) for key in bag) if isinstance(bag, dict) else [],
                **not_shared_marker(DataClass.CONTENT),
            }
    return out


class DeviceLabeler:
    """Stable per-request device labels: real names when inventory data is shared, else
    ``device-1``, ``device-2`` ... so a failure can still be discussed per device."""

    def __init__(self, policy: SharingPolicy) -> None:
        self._share = policy.inventory
        self._labels: dict[str, str] = {}

    def seed(self, names: set[str]) -> None:
        """Number ``names`` in sorted order (names not yet labeled), independent of call order."""
        for name in sorted(names):
            self.label(name)

    def label(self, name: str) -> str:
        if self._share:
            return name
        return self._labels.setdefault(name, f"device-{len(self._labels) + 1}")

    def matches(self, name: str, wanted: str) -> bool:
        return wanted in (name, self.label(name)) if self._share else wanted == self.label(name)

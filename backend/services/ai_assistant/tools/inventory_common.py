"""What the inventory tools, the filter tools and the glossary tools share (AT5-03).

The state key, the two refusal answers, the JSON encoder and the device-field helpers were private
names of ``inventory_tools`` that two other tool modules imported. They are public names here, so
no tool module imports a private name of another.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from services.ai_assistant.data_sharing import (
    DataClass,
    SharingPolicy,
    Withheld,
    withheld_marker,
)
from services.ai_assistant.inventory_contract import InventoryReader
from services.ai_assistant.tools.base import ToolContext, ToolOutput
from services.ai_assistant.tools.output import no_access

GROUPING_FIELDS = ("role", "platform", "location", "status", "device_type", "manufacturer")
TOP_GROUP_VALUES = 15
DEVICE_FIELDS = (
    "id",
    "name",
    "location",
    "role",
    "platform",
    "status",
    "device_type",
    "manufacturer",
    "primary_ip4",
    "serial",
    "tags",
    "custom_fields",
)
# The same names as a type, so a tool schema lists them and an unknown name is refused (a test pins
# that the two agree).
DeviceField = Literal[
    "id",
    "name",
    "location",
    "role",
    "platform",
    "status",
    "device_type",
    "manufacturer",
    "primary_ip4",
    "serial",
    "tags",
    "custom_fields",
]


@dataclass(frozen=True)
class InventoryState:
    reader: InventoryReader
    # The Nautobot source the page is bound to; recorded in the turn's audit line.
    source_id: str | None = None


def inventory_state(ctx: ToolContext) -> InventoryState:
    return ctx.extras["inventory"]


def record_inventory_source(ctx: ToolContext) -> None:
    """Put the page's Nautobot source into the audit line (``nautobot:<source_id>``), id only."""
    source_id = inventory_state(ctx).source_id
    if source_id:
        ctx.audit_refs.add(f"nautobot:{source_id}")


NO_ACCESS = no_access(
    "You cannot read Nautobot data here (missing permission or the source is unavailable)."
)
# Same sentence as the other Nautobot tools (``nautobot_query_reader.BUDGET_REFUSAL``, D4-a); the
# reader module imports this one, so the text is repeated here and pinned equal by a test.
RATE_LIMITED = ToolOutput(
    "Too many Nautobot reads in a short time (each tool call counts against the budget); "
    "ask the user to try again in a minute.",
    is_error=True,
)


def json_text(value: Any) -> str:
    return json.dumps(value, default=str, indent=1)


# Device fields that need more than the base inventory switch.
_FIELD_CLASS: dict[str, DataClass] = {
    "primary_ip4": DataClass.ADDRESSES,
    "serial": DataClass.ADDRESSES,
    "custom_fields": DataClass.CUSTOM_FIELDS,
}


def allowed_fields(policy: SharingPolicy, fields: Sequence[str]) -> tuple[list[str], Withheld]:
    """Requested fields the user's opt-ins allow, plus the ones withheld with the marker of the
    class that releases them."""
    allowed = ["id"]
    withheld: Withheld = {}
    for name in fields:
        if name not in DEVICE_FIELDS or name == "id":
            continue
        needed = _FIELD_CLASS.get(name)
        if needed is None or policy.allows(needed):
            allowed.append(name)
        else:
            withheld[name] = withheld_marker(needed)
    return allowed, withheld


def project(device: dict[str, Any], fields: list[str]) -> dict[str, Any]:
    return {f: device.get(f) for f in fields}


def group_counts(devices: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for field_name in GROUPING_FIELDS:
        counts = Counter(str(d.get(field_name) or "(none)") for d in devices)
        out[field_name] = dict(counts.most_common(TOP_GROUP_VALUES))
    return out

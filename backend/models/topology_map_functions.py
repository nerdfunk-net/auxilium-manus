"""Which function a device has on a Topology Map: the rules (doc/TOPOLOGY_MAP.md)."""

from __future__ import annotations

import re
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

BUILT_IN_FUNCTIONS = (
    "Core",
    "Distribution",
    "Access",
    "WAN router",
    "Firewall",
    "Spine",
    "Leaf",
    "Border",
    "Server",
    "AP",
)
# What a device is when no rule matches it.
UNKNOWN_FUNCTION = "Unknown"
MAX_RULES = 200
MAX_CUSTOM_FUNCTIONS = 30
# As many as a map draws (``MAX_DRAWN_NODES``).
MAX_RESOLVED_DEVICES = 150

FunctionName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]

RuleSource = Literal["tag", "custom_field", "role", "name"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class FunctionRule(_Model):
    """One rule. A ``name`` value is a regular expression; it ignores case and matches anywhere."""

    source: RuleSource
    # The custom field to look at; only for ``custom_field``.
    field: str = Field(default="", max_length=100)
    value: str = Field(min_length=1, max_length=200)
    function: FunctionName

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.source == "custom_field") != bool(self.field):
            raise ValueError("A custom field rule, and only that, names a field")
        if self.source == "name":
            # Compiled only. Whoever applies it must use core/regex_isolated.py.
            try:
                re.compile(self.value, re.IGNORECASE)
            except (re.error, RecursionError, OverflowError) as exc:
                raise ValueError(f"Not a regular expression: {self.value}") from exc
        return self


class DeviceFunctionSettings(_Model):
    """One list for the installation. The first rule that matches a device decides."""

    custom_functions: list[FunctionName] = Field(
        default_factory=list, max_length=MAX_CUSTOM_FUNCTIONS
    )
    rules: list[FunctionRule] = Field(default_factory=list, max_length=MAX_RULES)

    @model_validator(mode="after")
    def _known_functions(self) -> Self:
        taken = {name.casefold() for name in (*BUILT_IN_FUNCTIONS, UNKNOWN_FUNCTION)}
        for name in self.custom_functions:
            if name.casefold() in taken:
                raise ValueError(f"There is already a function named {name}")
            taken.add(name.casefold())
        known = {*BUILT_IN_FUNCTIONS, *self.custom_functions}
        for rule in self.rules:
            if rule.function not in known:
                raise ValueError(f"Unknown function: {rule.function}")
        return self


class ResolveDevice(_Model):
    # As drawn; name rules look at this.
    name: str = Field(min_length=1, max_length=255)
    # Its name in Nautobot; ``None`` for a neighbour that is not there.
    inventory_name: str | None = Field(default=None, max_length=255)


class ResolveRequest(_Model):
    source_id: str = Field(min_length=1, max_length=64)
    devices: list[ResolveDevice] = Field(max_length=MAX_RESOLVED_DEVICES)


class DeviceFunction(BaseModel):
    function: str
    # The number of the rule that decided, from 1; ``None`` when none matched.
    rule: int | None = None
    # Why the rules could not look at everything about this device.
    note: str | None = None


class ResolveResponse(BaseModel):
    # By the drawn name.
    functions: dict[str, DeviceFunction]
    # Rules that could not be applied.
    warnings: list[str] = []

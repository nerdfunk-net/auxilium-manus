"""The function of each device of a map, by the saved rules (doc/TOPOLOGY_MAP.md)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from nautobot_read.queries import dcim

from core.regex_isolated import run_regex
from models.topology_map_functions import (
    UNKNOWN_FUNCTION,
    DeviceFunction,
    DeviceFunctionSettings,
    FunctionRule,
    ResolveDevice,
    ResolveResponse,
)
from services.topology_map.neighbors import build_reader

# One name can be many devices (other locations or tenants); far above what a list of names holds.
ROWS_PER_NAME = 100
# Slow rules that are looked at one by one before the rest of them are left out unseen.
MAX_SLOW_RULES = 5
_AMBIGUOUS = (
    "Nautobot has more than one device of this name, so its tags, role and custom fields "
    "were not used."
)

LoadFacts = Callable[[list[str]], Awaitable[list[dict[str, Any]]]]


class FunctionRuleError(Exception):
    """The rules cannot be applied; the message is safe to show."""


def _same(found: Any, wanted: str) -> bool:
    values = found if isinstance(found, list) else [found]
    return any(v is not None and str(v).casefold() == wanted.casefold() for v in values)


def _facts_match(rule: FunctionRule, facts: dict[str, Any]) -> bool:
    if rule.source == "tag":
        return any(_same(tag.get("name"), rule.value) for tag in facts.get("tags") or [])
    if rule.source == "role":
        return _same((facts.get("role") or {}).get("name"), rule.value)
    return _same((facts.get("_custom_field_data") or {}).get(rule.field), rule.value)


async def _ask(rules: Sequence[FunctionRule], asked: list[tuple[int, str]]) -> list[Any]:
    """The answer to each ``(rule index, name)``: a ``bool``, or why there is none."""
    items = [
        {"text": name, "pattern": f"(?i){rules[index].value}", "mode": "find"}
        for index, name in asked
    ]
    outcome = await run_regex({"op": "match_many", "items": items})
    if not outcome.ok:
        raise FunctionRuleError(outcome.error or "The name rules cannot be applied")
    return outcome.result


async def _name_matches(
    rules: Sequence[FunctionRule], names: Sequence[str]
) -> tuple[set[tuple[int, str]], list[str]]:
    """``(rule index, name)`` for every name rule that matches, and the rules left out.

    Runs in a killable process, which has one time budget for a batch. A slow rule uses it up and
    leaves later ones unanswered, so the first unanswered rule is asked about alone: if it still
    has no answer it is the slow one and is left out; then the rest are asked again.
    """
    pending = [
        (index, name) for index, rule in enumerate(rules) if rule.source == "name" for name in names
    ]
    matched: set[tuple[int, str]] = set()
    slow: list[int] = []

    def keep(asked: list[tuple[int, str]], answers: list[Any]) -> list[tuple[int, str]]:
        matched.update(key for key, found in zip(asked, answers, strict=True) if found is True)
        return [
            key for key, found in zip(asked, answers, strict=True) if not isinstance(found, bool)
        ]

    while pending and len(slow) < MAX_SLOW_RULES:
        pending = keep(pending, await _ask(rules, pending))
        if not pending:
            break
        first = pending[0][0]
        alone = [key for key in pending if key[0] == first]
        pending = [key for key in pending if key[0] != first]
        if keep(alone, await _ask(rules, alone)):
            slow.append(first)
    slow.extend(sorted({index for index, _ in pending}))
    # A rule that is left out decides for no device, also not for those it did answer.
    matched = {key for key in matched if key[0] not in slow}
    warnings = [
        f"Rule {index + 1} was left out: its expression takes too long." for index in sorted(slow)
    ]
    return matched, warnings


async def resolve_functions(
    settings: DeviceFunctionSettings,
    devices: Sequence[ResolveDevice],
    load: LoadFacts,
) -> ResolveResponse:
    rules = settings.rules
    matched_names, warnings = await _name_matches(rules, [d.name for d in devices])
    wanted = sorted({d.inventory_name for d in devices if d.inventory_name})
    rows: dict[str, list[dict[str, Any]]] = {}
    if wanted and any(rule.source != "name" for rule in rules):
        for row in await load(wanted):
            rows.setdefault(str(row.get("name", "")).casefold(), []).append(row)

    def decide(device: ResolveDevice) -> DeviceFunction:
        found = rows.get((device.inventory_name or "").casefold(), [])
        known = found[0] if len(found) == 1 else None
        note = _AMBIGUOUS if len(found) > 1 else None
        for index, rule in enumerate(rules):
            if rule.source == "name":
                matches = (index, device.name) in matched_names
            else:
                matches = known is not None and _facts_match(rule, known)
            if matches:
                return DeviceFunction(function=rule.function, rule=index + 1, note=note)
        return DeviceFunction(function=UNKNOWN_FUNCTION, note=note)

    return ResolveResponse(functions={d.name: decide(d) for d in devices}, warnings=warnings)


def build_loader(user_id: int, source_id: str) -> LoadFacts:
    async def load(names: list[str]) -> list[dict[str, Any]]:
        context = await build_reader(user_id, source_id).context()
        return await dcim.list_device_identities(
            context,
            names=names,
            max_items=ROWS_PER_NAME * len(names),
            custom_fields=True,
            details=True,
        )

    return load

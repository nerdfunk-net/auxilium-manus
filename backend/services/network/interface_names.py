"""Canonical interface names, so CDP, LLDP, Batfish, configs and Nautobot can be compared.

The same port appears as ``Gig 1/0/1`` (CDP summary), ``GigabitEthernet1/0/1`` (CDP detail,
configs, Batfish), ``Gi1/0/1`` (route tables) and ``Eth1/1`` / ``Ethernet1/1`` (NX-OS). The
canonical form is the long IOS-style name without a space. Names that match no known prefix
(``mgmt0``, ``ge-0/0/1``, ``Management``) are returned trimmed and unchanged, so a comparison of
two unknown names is still exact. Pure and side-effect free (doc/AI_TOOL_CHAIN.md §24.14).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

# (alias prefixes in lower case, canonical long name). Longest alias wins, so ``twe`` is never read
# as ``t`` + ``we``. An alias must be followed by a digit (optionally after spaces) to count.
_PREFIXES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("gigabitethernet", "gigabit", "gig", "gi"), "GigabitEthernet"),
    (("fastethernet", "fas", "fa"), "FastEthernet"),
    (("tengigabitethernet", "tengigabit", "tengige", "ten", "te"), "TenGigabitEthernet"),
    (("twentyfivegige", "twe"), "TwentyFiveGigE"),
    (("fortygigabitethernet", "fortygige", "fo"), "FortyGigabitEthernet"),
    (("hundredgige", "hu"), "HundredGigE"),
    (("ethernet", "eth", "et"), "Ethernet"),
    (("port-channel", "portchannel", "po"), "Port-channel"),
    (("loopback", "lo"), "Loopback"),
    (("vlan", "vl"), "Vlan"),
)

_ALIASES: tuple[tuple[str, str], ...] = tuple(
    sorted(
        ((alias, canonical) for aliases, canonical in _PREFIXES for alias in aliases),
        key=lambda pair: len(pair[0]),
        reverse=True,
    )
)
_NAME = re.compile(r"(?P<prefix>[A-Za-z-]+?)\s*(?P<rest>\d[\d/.:]*)", re.ASCII)


def canonical_interface_name(raw: str) -> str:
    """The canonical long name of ``raw``, or ``raw`` trimmed when its prefix is unknown."""
    name = raw.strip()
    match = _NAME.fullmatch(name)
    if match is None:
        return name
    prefix = match.group("prefix").lower()
    for alias, canonical in _ALIASES:
        if prefix == alias:
            return f"{canonical}{match.group('rest')}"
    return name


def same_interface(first: str, second: str) -> bool:
    """True when both names are non-empty and canonicalise to the same port."""
    left = canonical_interface_name(first).lower()
    right = canonical_interface_name(second).lower()
    return bool(left) and left == right


# The short forms people and tables (MAC table, client data) use for a canonical long name. IOS
# prints ``Et1/5`` and NX-OS ``Eth1/5`` for ``Ethernet1/5``.
_SHORT_NAMES: dict[str, tuple[str, ...]] = {
    "GigabitEthernet": ("Gi",),
    "FastEthernet": ("Fa",),
    "TenGigabitEthernet": ("Te",),
    "TwentyFiveGigE": ("Twe",),
    "FortyGigabitEthernet": ("Fo",),
    "HundredGigE": ("Hu",),
    "Ethernet": ("Eth", "Et"),
    "Port-channel": ("Po",),
    "Loopback": ("Lo",),
    "Vlan": ("Vl",),
}


def short_interface_name(raw: str) -> str:
    """``GigabitEthernet1/0/1`` -> ``Gi1/0/1``; a name of an unknown kind is returned as it is."""
    canonical = canonical_interface_name(raw)
    for long_name, shorts in _SHORT_NAMES.items():
        if canonical.startswith(long_name) and canonical[len(long_name) :][:1].isdigit():
            return f"{shorts[0]}{canonical[len(long_name) :]}"
    return canonical


def is_complete_interface_name(raw: str) -> bool:
    """True for a whole interface name of a known kind (``Po51``, ``Gi1/0/1``), not for a part.

    ``Gi1/0/``, ``Gi`` and ``mgmt0`` are not: a tool treats them as text to look for.
    """
    match = _NAME.fullmatch(raw.strip())
    if match is None or not match.group("rest")[-1].isdigit():
        return False
    prefix = match.group("prefix").lower()
    return any(prefix == alias for alias, _ in _ALIASES)


def interface_name_variants(raw: str) -> tuple[str, ...]:
    """The spellings to try for ``raw``: as typed, the canonical long name and the short forms.

    ``Po51`` -> ``Po51``, ``Port-channel51``; ``port-channel 51`` -> ``port-channel 51``,
    ``Port-channel51``, ``Po51``. A name that is not one interface name (an unknown prefix, or
    trailing text) has only the form as typed.
    """
    typed = raw.strip()
    if _NAME.fullmatch(typed) is None:
        return (typed,) if typed else ()
    canonical = canonical_interface_name(typed)
    variants = [typed, canonical]
    for long_name, shorts in _SHORT_NAMES.items():
        if canonical.startswith(long_name) and canonical[len(long_name) :][:1].isdigit():
            variants.extend(f"{short}{canonical[len(long_name) :]}" for short in shorts)
    seen: set[str] = set()
    unique: list[str] = []
    for name in variants:
        if name.lower() not in seen:
            seen.add(name.lower())
            unique.append(name)
    return tuple(unique)


# -- a typed name against the names of one device ---------------------------------------------

_MIN_ABBREVIATION_LETTERS = 2
_NAME_PARTS = re.compile(r"([A-Za-z][A-Za-z-]*?)(\d[\d/.:]*)")


def _has_known_prefix(typed: str) -> bool:
    """Whether ``typed`` is a name whose type prefix the table above knows (``Gi``, ``Gig 0/1``)."""
    match = _NAME.fullmatch(typed)
    return match is not None and match.group("prefix").lower() in {a for a, _ in _ALIASES}


def _same_or_sub_interface(name: str, typed: str) -> bool:
    """The canonical names are equal; a ``typed`` name without a subinterface number also
    includes the subinterfaces of that port (``Gi0/1`` includes ``GigabitEthernet0/1.100``)."""
    have, ask = (
        canonical_interface_name(name).casefold(),
        canonical_interface_name(typed).casefold(),
    )
    if have == ask:
        return True
    rest = _NAME.fullmatch(typed)
    return rest is not None and "." not in rest.group("rest") and have.startswith(f"{ask}.")


def _prefix_matches(name: str, wanted: str) -> bool:
    """The fallback for a prefix the table does not know: its letters are a prefix of the type's.

    ``Giga0/1`` fits ``GigabitEthernet0/1``, ``Se0/1`` fits ``Serial0/1``. An abbreviation needs at
    least two letters, the numbers must be equal, and a ``wanted`` name without a subinterface
    number also includes the subinterfaces.
    """
    have, ask = _NAME_PARTS.fullmatch(name.strip()), _NAME_PARTS.fullmatch(wanted)
    if have is None or ask is None or len(ask.group(1)) < _MIN_ABBREVIATION_LETTERS:
        return False
    if not have.group(1).casefold().startswith(ask.group(1).casefold()):
        return False
    have_number, ask_number = have.group(2), ask.group(2)
    return have_number == ask_number or (
        "." not in ask_number and have_number.startswith(f"{ask_number}.")
    )


def abbreviation_matches(name: str, wanted: str) -> bool:
    """Whether ``wanted`` names the interface ``name``: the full name, or an abbreviation of it.

    A type prefix the table above knows (``Gi``, ``Gig 0/1``, ``TenGigE``, ``Po``) is decided by the
    table, so it is the one rule the neighbour join of the interface tools uses too. Any other
    prefix keeps the older rule (``_prefix_matches``). Case is ignored; ``Gi0/1`` matches
    ``GigabitEthernet0/1`` and its subinterfaces but not ``GigabitEthernet0/10``.
    """
    typed = wanted.strip()
    if not typed:
        return False
    if name.strip().casefold() == typed.casefold():
        return True
    if _has_known_prefix(typed):
        return _same_or_sub_interface(name, typed)
    return _prefix_matches(name, typed)


def abbreviation_clash(names: Iterable[str], wanted: str) -> tuple[str, ...]:
    """The matched names when ``wanted`` is an abbreviation that fits more than one interface type.

    ``Se0/1`` fits ``Serial0/1`` and ``Service-Engine0/1``: answering for both would put one
    interface's errors under the other's name. A prefix the table knows names one type (``Po1`` is
    ``Port-channel1``, never ``Port1``: ``abbreviation_matches`` answers for that type only), and a
    full name (some interface has exactly that name) is never a clash. Empty when there is none.
    """
    typed = wanted.strip()
    matched = [n for n in names if abbreviation_matches(n, typed)]
    if any(n.casefold() == typed.casefold() for n in matched):
        return ()
    types = {m.group(1).casefold() for n in matched if (m := _NAME_PARTS.fullmatch(n.strip()))}
    return tuple(matched) if len(types) > 1 else ()

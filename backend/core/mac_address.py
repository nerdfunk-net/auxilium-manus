"""The one place that knows what a MAC address looks like.

``aabb.cc00.0100``, ``aa-bb-cc-00-01-00``, ``aa:bb:cc:00:01:00`` and ``aabbcc000100`` all give the
same twelve digits. Everything that reads or spells a MAC (the ACI service, the interface values,
the client data tables and tools, Catalyst Center) goes through these functions; no other module
keeps its own separator pattern or 12-digit check.
"""

from __future__ import annotations

import re

_SEPARATORS = re.compile(r"[.:\-\s]")
# The spellings of a MAC address; anything else with twelve hex digits behind arbitrary separators
# is not one (192.168.100.100 and 1111:2222:3333:: have twelve).
_NOTATIONS = re.compile(
    r"^(?:[0-9a-f]{12}|(?:[0-9a-f]{2}:){5}[0-9a-f]{2}|(?:[0-9a-f]{2}-){5}[0-9a-f]{2}|(?:[0-9a-f]{4}\.){2}[0-9a-f]{4})$",
    re.IGNORECASE,
)


def mac_chars(value: str) -> str:
    """*value* without separators, lower case; for a partial address typed by a user as well."""
    return _SEPARATORS.sub("", value).lower()


def mac_digits(value: object) -> str | None:
    """The twelve lowercase hex digits of *value*, or ``None`` if it is not a MAC address.

    Accepted: ``aabbccddeeff``, ``aa:bb:cc:dd:ee:ff``, ``aa-bb-cc-dd-ee-ff`` and
    ``aabb.ccdd.eeff`` (any case, surrounding whitespace ignored).
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    return mac_chars(text) if _NOTATIONS.match(text) else None


def colon_mac(value: object, *, upper: bool = True) -> str | None:
    """``aa:bb:cc:00:01:00`` (upper case by default), or ``None`` if *value* is not a MAC."""
    digits = mac_digits(value)
    if digits is None:
        return None
    text = ":".join(digits[i : i + 2] for i in range(0, 12, 2))
    return text.upper() if upper else text


def dotted_mac(value: object) -> str | None:
    """``aabb.cc00.0100`` (the notation of the client data tables), or ``None`` if not a MAC."""
    digits = mac_digits(value)
    return None if digits is None else f"{digits[0:4]}.{digits[4:8]}.{digits[8:12]}"

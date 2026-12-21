"""Timestamp conversion for the ``timestamp`` mode of update-attribute.

A source text in an unknown, varying format ("21-Dec-2026", "2026/12/21 15:39") is parsed with
``dateutil`` and written back with a ``strftime`` format the author chose (Nautobot wants
``%Y-%m-%d``). Month names are English only. Parsing is strict (no ``fuzzy``): a date pulled out of
surrounding text could be silently wrong, so extraction belongs to a regex entry in front.
Timezones are not converted: a naive input stays naive, an input with an offset keeps it.
The source ``now()`` stands for the current time in UTC instead of a stored value; it may carry
an offset such as ``now() + 30d`` or ``now() - 1y + 2w`` (units: s, min, h, d, w, mo, y).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any

from dateutil import parser as dateutil_parser
from dateutil.relativedelta import relativedelta

# Longest source text that is parsed. Real timestamps are far shorter; a longer text is data of
# another kind, and the cap keeps a pathological cell from reaching the parser.
MAX_TIMESTAMP_LENGTH = 64

# Caps on what a workflow author may configure: a stored workflow must not make every device walk a
# huge format list. The probe request model mirrors them (models/update_attribute.py).
MAX_FORMAT_LENGTH = 200
MAX_INPUT_FORMATS = 20

# ``now()`` as a source: the current time, not an attribute path, with optional offset terms.
_NOW_START = re.compile(r"\s*now\s*\(", re.IGNORECASE)
_NOW_EXPRESSION = re.compile(r"\s*now\s*\(\s*\)((?:\s*[+-]\s*\d+\s*[a-z]+)*)\s*", re.IGNORECASE)
_OFFSET_TERM = re.compile(r"([+-])\s*(\d+)\s*([a-z]+)", re.IGNORECASE)
_OFFSET_UNITS = {
    "s": "seconds",
    "min": "minutes",
    "h": "hours",
    "d": "days",
    "w": "weeks",
    "mo": "months",
    "y": "years",
}
_MAX_OFFSET_AMOUNT = 100_000
_NOW_SYNTAX = "now() or now() + 30d (units: s, min, h, d, w, mo, y; terms may be chained)"

# strftime directives that give the same text on every platform and in every locale. ``%n`` and
# ``%t`` (a newline, a tab), ``%c`` / ``%x`` / ``%X`` (locale text) and platform-only codes are out.
_OUTPUT_DIRECTIVES = frozenset("aAbBdefFGHIjmMpSTuUVwWyYzZ")
_FORMAT_TOKEN = re.compile(r"%(.?)", re.DOTALL)


def _now_offset(text: str) -> relativedelta | None:
    """The offset of a ``now()`` expression, ``None`` when *text* is no ``now(...)`` at all."""
    if _NOW_START.match(text) is None:
        return None
    match = _NOW_EXPRESSION.fullmatch(text)
    if match is None:
        raise ValueError(
            f"source '{text.strip()}' is not a valid now() expression: use {_NOW_SYNTAX}"
        )
    amounts: dict[str, int] = {}
    for sign, digits, unit in _OFFSET_TERM.findall(match.group(1)):
        field = _OFFSET_UNITS.get(unit.lower())
        amount = int(digits)
        if field is None or amount > _MAX_OFFSET_AMOUNT:
            raise ValueError(
                f"offset '{sign}{digits}{unit}' of now() is not valid: use {_NOW_SYNTAX}"
            )
        amounts[field] = amounts.get(field, 0) + (amount if sign == "+" else -amount)
    return relativedelta(
        years=amounts.get("years", 0),
        months=amounts.get("months", 0),
        weeks=amounts.get("weeks", 0),
        days=amounts.get("days", 0),
        hours=amounts.get("hours", 0),
        minutes=amounts.get("minutes", 0),
        seconds=amounts.get("seconds", 0),
    )


def is_now_expression(text: str) -> bool:
    """True when *text* is the source ``now()`` with an optional offset.

    Raises ``ValueError`` for text that starts like ``now(`` but is not valid (``now() + 5x``), so a
    typo is a configuration error and not an attribute path that quietly resolves to nothing.
    """
    return _now_offset(str(text)) is not None


def utc_now() -> datetime:
    """The current time in UTC; one seam so a test can fix the clock."""
    return datetime.now(UTC)


def validate_output_format(raw: str) -> str:
    """Return the stripped ``strftime`` format or raise ``ValueError`` (user-safe message).

    A format needs at least one real directive (``%Y``); ``%%`` is a literal percent sign, a
    trailing lone ``%`` or an unknown directive (``%Q``, ``%n``) is refused.
    """
    output_format = str(raw).strip()
    message = "output_format must be a strftime format such as %Y-%m-%d"
    if not output_format:
        raise ValueError(message)
    if len(output_format) > MAX_FORMAT_LENGTH:
        raise ValueError(f"output_format is longer than {MAX_FORMAT_LENGTH} characters")
    directives = 0
    for code in _FORMAT_TOKEN.findall(output_format):
        if code == "%":
            continue
        if code not in _OUTPUT_DIRECTIVES:
            raise ValueError(f"{message} (unsupported or incomplete directive '%{code}')")
        directives += 1
    if directives == 0:
        raise ValueError(message)
    return output_format


def validate_input_formats(input_formats: Sequence[str]) -> list[str]:
    """Return the stripped, non-empty ``strptime`` formats or raise ``ValueError``."""
    formats = [str(item).strip() for item in input_formats if str(item).strip()]
    if len(formats) > MAX_INPUT_FORMATS:
        raise ValueError(f"input_formats takes at most {MAX_INPUT_FORMATS} formats")
    for item in formats:
        if len(item) > MAX_FORMAT_LENGTH:
            raise ValueError(f"an input format is longer than {MAX_FORMAT_LENGTH} characters")
        if "%" not in item:
            raise ValueError(f"input format '{item}' must be a strptime format such as %d/%m/%Y")
    return formats


def _parse_with_formats(text: str, input_formats: Sequence[str]) -> datetime | None:
    for item in input_formats:
        with suppress(ValueError):  # a format that does not fit is the normal case
            return datetime.strptime(text, item)
    return None


def parse_timestamp(
    text: str,
    *,
    dayfirst: bool = True,
    yearfirst: bool = False,
    input_formats: Sequence[str] = (),
) -> datetime | None:
    """Parse *text* into a ``datetime``; ``None`` when it is not a timestamp.

    Explicit *input_formats* are tried first (in order), then dateutil guesses. An ambiguous
    ``03/04/2026`` is read day first unless *dayfirst* is false.
    """
    formats = validate_input_formats(input_formats)
    cleaned = str(text).strip()
    if not cleaned or len(cleaned) > MAX_TIMESTAMP_LENGTH:
        return None

    explicit = _parse_with_formats(cleaned, formats)
    if explicit is not None:
        return explicit

    return _guess_complete_date(cleaned, dayfirst=dayfirst, yearfirst=yearfirst)


# Two different fill-in dates: a field that comes out the same under both was in the text.
_FILL_A = datetime(2000, 1, 1)
_FILL_B = datetime(2001, 2, 3)


def _guess_complete_date(text: str, *, dayfirst: bool, yearfirst: bool) -> datetime | None:
    """Guess with dateutil, but only accept a text that holds a year, a month and a day.

    dateutil fills what the text lacks from a default date, so "2026", "Dec" or "15:39" would
    become a plausible date made up from today. Parsing against two different defaults tells the
    fields that were read from the fields that were filled in; any filled-in date field refuses.
    """
    try:
        first = dateutil_parser.parse(text, default=_FILL_A, dayfirst=dayfirst, yearfirst=yearfirst)
        second = dateutil_parser.parse(
            text, default=_FILL_B, dayfirst=dayfirst, yearfirst=yearfirst
        )
    except ValueError, OverflowError:
        # ParserError is a ValueError: "not a timestamp" is data, the caller decides what to do.
        return None
    if (first.year, first.month, first.day) != (second.year, second.month, second.day):
        return None
    return first


def convert_timestamp(
    text: str,
    *,
    output_format: str,
    dayfirst: bool = True,
    yearfirst: bool = False,
    input_formats: Sequence[str] = (),
) -> str | None:
    """Return *text* rewritten with *output_format*, or ``None`` if it is not a timestamp."""
    validated_format = validate_output_format(output_format)
    parsed = parse_timestamp(
        text, dayfirst=dayfirst, yearfirst=yearfirst, input_formats=input_formats
    )
    if parsed is None:
        return None
    return parsed.strftime(validated_format)


def convert_now(*, output_format: str, expression: str = "now()") -> str:
    """The current UTC time, moved by the offset of *expression*, written with *output_format*."""
    validated_format = validate_output_format(output_format)
    offset = _now_offset(str(expression))
    if offset is None:
        raise ValueError(f"source '{expression}' is not a now() expression")
    try:
        moved = utc_now() + offset
    except (ValueError, OverflowError) as exc:
        raise ValueError(
            f"the offset of '{expression.strip()}' leaves the supported dates"
        ) from exc
    return moved.strftime(validated_format)


def probe_timestamp_transform(
    *,
    source_text: str,
    output_format: str,
    dayfirst: bool = True,
    yearfirst: bool = False,
    input_formats: Sequence[str] = (),
) -> dict[str, Any]:
    """Return the converted value for the editor's preview."""
    if is_now_expression(source_text):
        destination_value: str | None = convert_now(
            output_format=output_format, expression=source_text
        )
    else:
        destination_value = convert_timestamp(
            source_text,
            output_format=output_format,
            dayfirst=dayfirst,
            yearfirst=yearfirst,
            input_formats=input_formats,
        )
    return {
        "parsed": destination_value is not None,
        "source_text": source_text,
        "destination_value": destination_value,
    }

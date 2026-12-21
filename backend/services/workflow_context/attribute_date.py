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
# A text that starts with a four-digit year ("2026-12-08") or is a compact YYYYMMDD ("20261208").
# dateutil's day-first reading would swap month and day of both.
_YEAR_FIRST = re.compile(r"\d{4}[-/.]\d|(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])$")
# What the quoted offset of ``now('-10d')`` may look like: signed terms of amount and unit.
_OFFSET_ARGUMENT = re.compile(r"(?:\s*[+-]\s*\d+\s*[a-z]+)*\s*", re.IGNORECASE)
_OFFSET_ARGUMENT_SYNTAX = (
    "a signed offset such as '-10d' or '-1y + 2w' (units: s, min, h, d, w, mo, y)"
)
# strptime directives accepted in a ``toDate`` format (no locale-dependent ones).
_INPUT_DIRECTIVES = frozenset("aAwdbBmyYHIpMSfzZjUW%")
_FORMAT_TOKEN_ANY = re.compile(r"%(.?)", re.DOTALL)
_MAX_OFFSET_AMOUNT = 100_000
_NOW_SYNTAX = "now() or now() + 30d (units: s, min, h, d, w, mo, y; terms may be chained)"

# strftime directives that give the same text on every platform and in every locale. ``%n`` and
# ``%t`` (a newline, a tab), ``%c`` / ``%x`` / ``%X`` (locale text) and platform-only codes are out.
_OUTPUT_DIRECTIVES = frozenset("aAbBdefFGHIjmMpSTuUVwWyYzZ")
_FORMAT_TOKEN = re.compile(r"%(.?)", re.DOTALL)


def now_offset(text: str) -> relativedelta | None:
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


def to_epoch(moment: datetime) -> float:
    """UTC epoch seconds of *moment*; a naive value counts as UTC (see the module docstring)."""
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).timestamp()


def epoch_now(offset_text: str = "", *, midnight: bool = False) -> float:
    """Epoch seconds of the current UTC time moved by *offset_text* (``'-10d'``, ``'-1y + 2w'``).

    An empty text is now; with *midnight* the time of day is dropped first (``today()``), so a
    date-only value compares by calendar day. ``ValueError`` (naming the quoted form) for a bad
    offset or one that leaves the supported dates.
    """
    function = "today" if midnight else "now"
    if _OFFSET_ARGUMENT.fullmatch(offset_text) is None:
        raise ValueError(f"{function}() takes {_OFFSET_ARGUMENT_SYNTAX}, got '{offset_text}'")
    try:
        offset = now_offset(f"now(){offset_text}")
    except ValueError:
        raise ValueError(
            f"{function}() takes {_OFFSET_ARGUMENT_SYNTAX}, got '{offset_text.strip()}'"
        ) from None
    base = utc_now()
    if midnight:
        base = base.replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        return to_epoch(base + offset) if offset is not None else to_epoch(base)
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"the offset '{offset_text.strip()}' leaves the supported dates") from exc


def check_epoch_formats(formats: Sequence[str]) -> list[str]:
    """Validate ``toDate`` formats; ``ValueError`` names the problem (used at save time).

    Beyond ``validate_input_formats``: only portable directives, and a format must name a year, a
    month and a day (``%Y``, ``%Y-%m`` or ``%m`` would make strptime invent the rest).
    """
    checked = validate_input_formats(formats)
    for item in checked:
        codes = {code for code in _FORMAT_TOKEN_ANY.findall(item) if code != "%"}
        unsupported = codes - _INPUT_DIRECTIVES
        if unsupported:
            raise ValueError(
                f"toDate format '{item}' uses unsupported directive %{min(unsupported)}"
            )
        has_day = "d" in codes or "j" in codes
        has_month = bool(codes & set("mbB")) or "j" in codes
        if not (codes & set("Yy") and has_month and has_day):
            raise ValueError(f"toDate format '{item}' must contain a year, a month and a day")
    return checked


def epoch_for_formats(text: str, formats: Sequence[str]) -> float | None:
    """Epoch seconds of *text* read with exactly one of *formats*; ``None`` if none fits.

    Never raises: a format that is not usable (too many, too long, incomplete, from device data)
    gives no value for that device instead of failing the step.
    """
    try:
        checked = check_epoch_formats(formats)
    except ValueError:
        return None
    cleaned = str(text).strip()
    if not checked or not cleaned or len(cleaned) > MAX_TIMESTAMP_LENGTH:
        return None
    parsed = _parse_with_formats(cleaned, checked)
    try:
        return None if parsed is None else to_epoch(parsed)
    except ValueError, OverflowError, OSError:
        return None


def epoch_for_text(text: str, *, dayfirst: bool = True) -> float | None:
    """Epoch seconds of a timestamp text, ``None`` when it is not a timestamp.

    Ambiguous numeric dates (``08/12/2026``) are day first; a text that starts with the year is
    year first. Use ``epoch_for_formats`` to pin one layout.
    """
    # dateutil with dayfirst swaps month and day of an ISO text ("2026-12-08" -> 8 Aug), so a text
    # that starts with a four-digit year is read year first.
    iso_like = _YEAR_FIRST.match(str(text).strip()) is not None
    parsed = parse_timestamp(
        text,
        dayfirst=dayfirst and not iso_like,
        yearfirst=iso_like,
    )
    try:
        return None if parsed is None else to_epoch(parsed)
    except ValueError, OverflowError, OSError:
        return None


def is_now_expression(text: str) -> bool:
    """True when *text* is the source ``now()`` with an optional offset.

    Raises ``ValueError`` for text that starts like ``now(`` but is not valid (``now() + 5x``), so a
    typo is a configuration error and not an attribute path that quietly resolves to nothing.
    """
    return now_offset(str(text)) is not None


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
    offset = now_offset(str(expression))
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

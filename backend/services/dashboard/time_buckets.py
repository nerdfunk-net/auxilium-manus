"""UTC time buckets shared by the dashboard run charts (runs per workflow, runs per status)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from models.dashboard import RunsGranularity

RANGE_SPAN: dict[str, timedelta] = {
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "90d": timedelta(days=90),
}


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def bucket_start(moment: datetime, granularity: RunsGranularity) -> datetime:
    """Start of the UTC hour / day / ISO week (Monday) / month containing ``moment``."""
    utc = as_utc(moment)
    hour = utc.replace(minute=0, second=0, microsecond=0)
    if granularity == "hour":
        return hour
    day = hour.replace(hour=0)
    if granularity == "day":
        return day
    if granularity == "week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1)


def next_bucket(start: datetime, granularity: RunsGranularity) -> datetime:
    if granularity == "hour":
        return start + timedelta(hours=1)
    if granularity == "day":
        return start + timedelta(days=1)
    if granularity == "week":
        return start + timedelta(weeks=1)
    year, month = (start.year + 1, 1) if start.month == 12 else (start.year, start.month + 1)
    return start.replace(year=year, month=month)

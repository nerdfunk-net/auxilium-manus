from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from models.schedules import ScheduleType

WorkflowVisibility = Literal["public", "private"]


class DashboardScheduleItem(BaseModel):
    schedule_id: int
    workflow_id: int
    workflow_name: str
    workflow_visibility: WorkflowVisibility
    schedule_type: ScheduleType
    cron_expression: str | None
    run_at: datetime | None
    next_run_at: datetime | None
    last_triggered_at: datetime | None


class DashboardScheduleListResponse(BaseModel):
    schedules: list[DashboardScheduleItem]


class DashboardRunItem(BaseModel):
    run_id: int
    workflow_id: int
    workflow_name: str
    status: str
    trigger_type: str
    triggered_by_username: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class DashboardRecentRunsResponse(BaseModel):
    runs: list[DashboardRunItem]


class DashboardNotificationItem(BaseModel):
    id: int
    run_id: int
    workflow_id: int
    workflow_name: str
    workflow_owner_username: str | None
    device_name: str | None
    severity: str
    message: str
    created_at: datetime


class DashboardNotificationListResponse(BaseModel):
    notifications: list[DashboardNotificationItem]


RunsGranularity = Literal["hour", "day", "week", "month"]
RunsRange = Literal["24h", "7d", "30d", "90d"]


class DashboardRunsWorkflow(BaseModel):
    """One chart series. ``workflow_id == 0`` is the folded "Other" series."""

    workflow_id: int
    workflow_name: str


class DashboardRunsBucket(BaseModel):
    bucket_start: datetime
    counts: dict[int, int]


class DashboardRunsTimeseriesResponse(BaseModel):
    granularity: RunsGranularity
    range: RunsRange
    range_start: datetime
    range_end: datetime
    workflows: list[DashboardRunsWorkflow]
    buckets: list[DashboardRunsBucket]


class DashboardKpiWindow(BaseModel):
    """Run counts of one time window. ``workflows`` is the number of distinct workflows run."""

    total: int
    success: int
    failed: int
    workflows: int


class DashboardRunKpisResponse(BaseModel):
    range: RunsRange
    current: DashboardKpiWindow
    previous: DashboardKpiWindow
    active_schedules: int


CalendarEventKind = Literal["run", "planned"]


class DashboardCalendarEvent(BaseModel):
    """A past run (real start and stop) or a planned fire (start only, the duration is unknown)."""

    id: str
    kind: CalendarEventKind
    # "report": a report schedule; ``workflow_id`` is None and ``workflow_name`` the report's name.
    target: Literal["workflow", "report"] = "workflow"
    workflow_id: int | None
    workflow_name: str
    schedule_id: int | None
    schedule_name: str | None
    start: datetime
    end: datetime | None
    status: str | None
    run_id: int | None


class DashboardScheduleCalendarResponse(BaseModel):
    range_start: datetime
    range_end: datetime
    # True when planned occurrences were cut at the cap (a very frequent cron over a long range).
    truncated: bool
    events: list[DashboardCalendarEvent]


class DashboardRunsStatusBucket(BaseModel):
    bucket_start: datetime
    # Always has the keys success, failed, cancelled and active (pending / running / paused).
    counts: dict[str, int]


class DashboardRunsStatusTimeseriesResponse(BaseModel):
    granularity: RunsGranularity
    range: RunsRange
    range_start: datetime
    range_end: datetime
    buckets: list[DashboardRunsStatusBucket]


# ---- Stored data card (generic aggregate over device_data_records) ----

DeviceDataMode = Literal["count_by_value", "count_records", "sum", "avg", "min", "max", "value"]


class DashboardDeviceDataKey(BaseModel):
    storage_key: str
    records: int


class DashboardDeviceDataKeysResponse(BaseModel):
    keys: list[DashboardDeviceDataKey]


class DashboardDeviceDataPathsResponse(BaseModel):
    storage_key: str
    # Dotted leaf paths seen in a sample of the records; "" means the record itself is a scalar.
    paths: list[str]


class DashboardDeviceDataGroup(BaseModel):
    value: str
    count: int
    # True for the one bucket that folds every value beyond the group cap into a single count;
    # its ``value`` is a label, never a stored value.
    other: bool = False


class DashboardDeviceDataResponse(BaseModel):
    mode: DeviceDataMode
    storage_key: str
    attribute_path: str
    total_records: int
    # count_by_value: records whose value equals match_value (None without a filter);
    # sum / avg / min / max: records that contributed a number.
    matched: int | None = None
    # Records without the attribute or with a non-scalar value (count_by_value), or without a
    # finite number (numeric modes).
    skipped: int = 0
    groups: list[DashboardDeviceDataGroup] = []
    number: float | None = None
    value: str | None = None
    device_name: str | None = None
    updated_at: datetime | None = None
    # True when this mode's result is not exact: the record cap cut a count_by_value / numeric
    # read, or count_by_value folded groups into the "other" bucket. count_records and value are
    # always exact.
    truncated: bool = False

from __future__ import annotations

import logging
from collections import Counter
from datetime import UTC, datetime
from typing import cast

from croniter import CroniterError, croniter
from sqlalchemy.orm import Session

from core.models.report_schedules import ReportSchedule
from core.models.schedules import WorkflowSchedule
from models.dashboard import (
    DashboardDeviceDataKey,
    DashboardDeviceDataKeysResponse,
    DashboardDeviceDataPathsResponse,
    DashboardDeviceDataResponse,
    DashboardKpiWindow,
    DashboardNotificationItem,
    DashboardNotificationListResponse,
    DashboardRecentRunsResponse,
    DashboardRunItem,
    DashboardRunKpisResponse,
    DashboardRunsBucket,
    DashboardRunsStatusBucket,
    DashboardRunsStatusTimeseriesResponse,
    DashboardRunsTimeseriesResponse,
    DashboardRunsWorkflow,
    DashboardScheduleCalendarResponse,
    DashboardScheduleItem,
    DashboardScheduleListResponse,
    DeviceDataMode,
    RunsGranularity,
    RunsRange,
    WorkflowVisibility,
)
from models.schedules import ScheduleType
from repositories.device_data_records_repository import DeviceDataRecordRepository
from repositories.notification_repository import NotificationRepository
from repositories.report_schedules_repository import ReportSchedulesRepository
from repositories.run_repository import RunRepository
from repositories.schedule_repository import ScheduleRepository
from services.dashboard import device_data_card
from services.dashboard.schedule_calendar import build_schedule_calendar
from services.dashboard.time_buckets import RANGE_SPAN as _RANGE_SPAN
from services.dashboard.time_buckets import as_utc as _as_utc
from services.dashboard.time_buckets import bucket_start as _bucket_start
from services.dashboard.time_buckets import next_bucket as _next_bucket

logger = logging.getLogger(__name__)

DEFAULT_RECENT_RUNS_LIMIT = 20
DEFAULT_NOTIFICATIONS_LIMIT = 10

# Series of the runs-by-status chart; any status that is not a finished one counts as active.
FINISHED_STATUSES = ("success", "failed", "cancelled")
ACTIVE_STATUS = "active"

# Chart colours come from a fixed 8-colour palette: 7 named series + "Other".
MAX_NAMED_SERIES = 7
OTHER_SERIES_ID = 0
OTHER_SERIES_NAME = "Other"


def compute_next_run(schedule: WorkflowSchedule | ReportSchedule) -> datetime | None:
    """When ``schedule`` fires next: ``run_at`` for a one-time one, else by its cron (UTC)."""
    if schedule.schedule_type == "once":
        return schedule.run_at

    if not schedule.cron_expression:
        return None

    now = datetime.now(UTC)
    base = schedule.last_triggered_at or now
    try:
        itr = croniter(schedule.cron_expression, base)
        next_run = itr.get_next(datetime)
        while next_run <= now:
            next_run = itr.get_next(datetime)
    except CroniterError, ValueError, TypeError:
        logger.warning(
            "Failed to compute next run for schedule_id=%s cron_expression=%r",
            schedule.id,
            schedule.cron_expression,
        )
        return None
    return next_run


class DashboardService:
    def __init__(self, db: Session) -> None:
        self._schedule_repo = ScheduleRepository(db)
        self._report_schedule_repo = ReportSchedulesRepository(db)
        self._run_repo = RunRepository(db)
        self._notification_repo = NotificationRepository(db)
        self._device_data_repo = DeviceDataRecordRepository(db)

    def list_schedules(self, user_id: int) -> DashboardScheduleListResponse:
        rows = self._schedule_repo.list_enabled_with_workflow(user_id)
        items = [
            DashboardScheduleItem(
                schedule_id=schedule.id,
                workflow_id=schedule.workflow_id,
                workflow_name=workflow_name,
                workflow_visibility=cast("WorkflowVisibility", workflow_visibility),
                schedule_type=cast("ScheduleType", schedule.schedule_type),
                cron_expression=schedule.cron_expression,
                run_at=schedule.run_at,
                next_run_at=compute_next_run(schedule),
                last_triggered_at=schedule.last_triggered_at,
            )
            for schedule, workflow_name, workflow_visibility in rows
        ]
        items.sort(key=lambda item: (item.next_run_at is None, item.next_run_at))
        return DashboardScheduleListResponse(schedules=items)

    def list_recent_runs(
        self, user_id: int, *, limit: int = DEFAULT_RECENT_RUNS_LIMIT
    ) -> DashboardRecentRunsResponse:
        rows = self._run_repo.list_recent_runs(user_id, limit=limit)
        items = [
            DashboardRunItem(
                run_id=run.id,
                workflow_id=run.workflow_id,
                workflow_name=workflow_name,
                status=run.status,
                trigger_type=run.trigger_type,
                triggered_by_username=triggered_by_username,
                started_at=run.started_at,
                finished_at=run.finished_at,
                created_at=run.created_at,
            )
            for run, triggered_by_username, workflow_name in rows
        ]
        return DashboardRecentRunsResponse(runs=items)

    def run_kpis(
        self, user_id: int, range_: RunsRange, *, now: datetime | None = None
    ) -> DashboardRunKpisResponse:
        """Run counts of the last ``range_`` and of the equally long window before it."""
        end = _as_utc(now) if now is not None else datetime.now(UTC)
        span = _RANGE_SPAN[range_]
        return DashboardRunKpisResponse(
            range=range_,
            current=self._kpi_window(user_id, end - span, end),
            previous=self._kpi_window(user_id, end - 2 * span, end - span),
            active_schedules=len(self._schedule_repo.list_enabled_with_workflow(user_id)),
        )

    def _kpi_window(self, user_id: int, since: datetime, until: datetime) -> DashboardKpiWindow:
        by_status, workflows = self._run_repo.count_runs_in_window(
            user_id, since=since, until=until
        )
        return DashboardKpiWindow(
            total=sum(by_status.values()),
            success=by_status.get("success", 0),
            failed=by_status.get("failed", 0),
            workflows=workflows,
        )

    def schedule_calendar(
        self,
        user_id: int,
        start: datetime,
        end: datetime,
        *,
        now: datetime | None = None,
        include_reports: bool = False,
        include_workflows: bool = True,
    ) -> DashboardScheduleCalendarResponse:
        """Past scheduled runs (start and stop) and planned fires (start only) in [start, end]."""
        return build_schedule_calendar(
            self._run_repo,
            self._schedule_repo,
            user_id,
            start,
            end,
            now if now is not None else datetime.now(UTC),
            report_repo=self._report_schedule_repo if include_reports else None,
            include_workflows=include_workflows,
        )

    def runs_status_timeseries(
        self,
        user_id: int,
        granularity: RunsGranularity,
        range_: RunsRange,
        *,
        now: datetime | None = None,
    ) -> DashboardRunsStatusTimeseriesResponse:
        """Runs per time bucket split by outcome (success / failed / cancelled / active)."""
        end = _as_utc(now) if now is not None else datetime.now(UTC)
        first = _bucket_start(end - _RANGE_SPAN[range_], granularity)
        rows = self._run_repo.list_run_statuses_since(user_id, since=first, until=end)

        series = (*FINISHED_STATUSES, ACTIVE_STATUS)
        per_bucket: dict[datetime, dict[str, int]] = {}
        cursor = first
        while cursor <= end:
            per_bucket[cursor] = dict.fromkeys(series, 0)
            cursor = _next_bucket(cursor, granularity)
        for status, created_at in rows:
            bucket = per_bucket.get(_bucket_start(created_at, granularity))
            if bucket is not None:
                bucket[status if status in FINISHED_STATUSES else ACTIVE_STATUS] += 1
        return DashboardRunsStatusTimeseriesResponse(
            granularity=granularity,
            range=range_,
            range_start=first,
            range_end=end,
            buckets=[
                DashboardRunsStatusBucket(bucket_start=start, counts=counts)
                for start, counts in per_bucket.items()
            ],
        )

    def runs_timeseries(
        self,
        user_id: int,
        granularity: RunsGranularity,
        range_: RunsRange,
        *,
        now: datetime | None = None,
    ) -> DashboardRunsTimeseriesResponse:
        """Runs per time bucket, split by workflow, over a continuous axis."""
        end = _as_utc(now) if now is not None else datetime.now(UTC)
        first = _bucket_start(end - _RANGE_SPAN[range_], granularity)
        rows = self._run_repo.list_run_times_since(user_id, since=first, until=end)

        totals: Counter[int] = Counter(workflow_id for workflow_id, _, _ in rows)
        names = {workflow_id: name for workflow_id, name, _ in rows}
        ranked = [workflow_id for workflow_id, _ in totals.most_common()]
        if len(ranked) > MAX_NAMED_SERIES + 1:
            named = set(ranked[:MAX_NAMED_SERIES])
        else:
            named = set(ranked)
        folded = len(ranked) > len(named)

        per_bucket: dict[datetime, Counter[int]] = {}
        cursor = first
        while cursor <= end:
            per_bucket[cursor] = Counter()
            cursor = _next_bucket(cursor, granularity)
        for workflow_id, _, created_at in rows:
            bucket = per_bucket.get(_bucket_start(created_at, granularity))
            if bucket is not None:
                bucket[workflow_id if workflow_id in named else OTHER_SERIES_ID] += 1

        workflows = [
            DashboardRunsWorkflow(workflow_id=wid, workflow_name=names[wid])
            for wid in ranked
            if wid in named
        ]
        if folded:
            workflows.append(
                DashboardRunsWorkflow(workflow_id=OTHER_SERIES_ID, workflow_name=OTHER_SERIES_NAME)
            )
        return DashboardRunsTimeseriesResponse(
            granularity=granularity,
            range=range_,
            range_start=first,
            range_end=end,
            workflows=workflows,
            buckets=[
                DashboardRunsBucket(bucket_start=start, counts=dict(counts))
                for start, counts in per_bucket.items()
            ],
        )

    def list_notifications(
        self, user_id: int, *, limit: int = DEFAULT_NOTIFICATIONS_LIMIT
    ) -> DashboardNotificationListResponse:
        rows = self._notification_repo.list_recent(user_id, limit=limit)
        items = [
            DashboardNotificationItem(
                id=notification.id,
                run_id=notification.run_id,
                workflow_id=notification.workflow_id,
                workflow_name=notification.workflow_name,
                workflow_owner_username=notification.workflow_owner_username,
                device_name=notification.device_name,
                severity=notification.severity,
                message=notification.message,
                created_at=notification.created_at,
            )
            for notification in rows
        ]
        return DashboardNotificationListResponse(notifications=items)

    # --- Stored Data card (store-in-db records; no per-user visibility on the table) ---

    def device_data_keys(self) -> DashboardDeviceDataKeysResponse:
        return DashboardDeviceDataKeysResponse(
            keys=[
                DashboardDeviceDataKey(storage_key=key, records=count)
                for key, count in self._device_data_repo.list_storage_keys(
                    limit=device_data_card.MAX_KEYS
                )
            ]
        )

    def device_data_paths(self, storage_key: str) -> DashboardDeviceDataPathsResponse:
        rows = self._device_data_repo.list_by_key(
            storage_key, limit=device_data_card.PATH_SAMPLE_RECORDS
        )
        return DashboardDeviceDataPathsResponse(
            storage_key=storage_key, paths=device_data_card.leaf_paths([row[1] for row in rows])
        )

    def device_data(
        self,
        *,
        storage_key: str,
        mode: DeviceDataMode,
        attribute_path: str = "",
        match_value: str | None = None,
        device_name: str | None = None,
        record_limit: int = device_data_card.MAX_RECORDS,
    ) -> DashboardDeviceDataResponse:
        """Each mode reads only what it needs: a count, one row, or the capped record stream."""
        repo = self._device_data_repo
        path = attribute_path.strip()
        total = repo.count_by_key(storage_key)
        if mode == "count_records":
            return device_data_card.count_records(storage_key=storage_key, total_records=total)
        if mode == "value":
            wanted = (device_name or "").strip()
            row = (
                repo.row_of_device(device_name=wanted, storage_key=storage_key)
                if wanted
                else repo.latest_by_key(storage_key)
            )
            return device_data_card.value_of(
                row, storage_key=storage_key, attribute_path=path, total_records=total
            )
        return device_data_card.aggregate(
            repo.iter_by_key(storage_key, limit=record_limit),
            total_records=total,
            record_limit=record_limit,
            storage_key=storage_key,
            mode=mode,
            attribute_path=path,
            match_value=match_value,
        )

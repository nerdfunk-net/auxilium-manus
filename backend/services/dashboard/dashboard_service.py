from __future__ import annotations

import logging
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import cast

from croniter import CroniterError, croniter
from sqlalchemy.orm import Session

from core.models.schedules import WorkflowSchedule
from models.dashboard import (
    DashboardKpiWindow,
    DashboardNotificationItem,
    DashboardNotificationListResponse,
    DashboardRecentRunsResponse,
    DashboardRunItem,
    DashboardRunKpisResponse,
    DashboardRunsBucket,
    DashboardRunsTimeseriesResponse,
    DashboardRunsWorkflow,
    DashboardScheduleCalendarResponse,
    DashboardScheduleItem,
    DashboardScheduleListResponse,
    RunsGranularity,
    RunsRange,
    WorkflowVisibility,
)
from models.schedules import ScheduleType
from repositories.notification_repository import NotificationRepository
from repositories.run_repository import RunRepository
from repositories.schedule_repository import ScheduleRepository
from services.dashboard.schedule_calendar import build_schedule_calendar

logger = logging.getLogger(__name__)

DEFAULT_RECENT_RUNS_LIMIT = 20
DEFAULT_NOTIFICATIONS_LIMIT = 10

# Chart colours come from a fixed 8-colour palette: 7 named series + "Other".
MAX_NAMED_SERIES = 7
OTHER_SERIES_ID = 0
OTHER_SERIES_NAME = "Other"
_RANGE_SPAN: dict[str, timedelta] = {
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "90d": timedelta(days=90),
}


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _bucket_start(moment: datetime, granularity: RunsGranularity) -> datetime:
    """Start of the UTC hour / day / ISO week (Monday) / month containing ``moment``."""
    utc = _as_utc(moment)
    hour = utc.replace(minute=0, second=0, microsecond=0)
    if granularity == "hour":
        return hour
    day = hour.replace(hour=0)
    if granularity == "day":
        return day
    if granularity == "week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1)


def _next_bucket(start: datetime, granularity: RunsGranularity) -> datetime:
    if granularity == "hour":
        return start + timedelta(hours=1)
    if granularity == "day":
        return start + timedelta(days=1)
    if granularity == "week":
        return start + timedelta(weeks=1)
    year, month = (start.year + 1, 1) if start.month == 12 else (start.year, start.month + 1)
    return start.replace(year=year, month=month)


def _compute_next_run(schedule: WorkflowSchedule) -> datetime | None:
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
    except (CroniterError, ValueError, TypeError):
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
        self._run_repo = RunRepository(db)
        self._notification_repo = NotificationRepository(db)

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
                next_run_at=_compute_next_run(schedule),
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
        self, user_id: int, start: datetime, end: datetime, *, now: datetime | None = None
    ) -> DashboardScheduleCalendarResponse:
        """Past scheduled runs (start and stop) and planned fires (start only) in [start, end]."""
        return build_schedule_calendar(
            self._run_repo,
            self._schedule_repo,
            user_id,
            start,
            end,
            now if now is not None else datetime.now(UTC),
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

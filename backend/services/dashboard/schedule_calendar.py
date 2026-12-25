"""The schedule calendar: past scheduled runs (real start and stop) and planned fires (start only).

A run that already happened carries its real ``started_at`` / ``finished_at``. A fire that has not
happened yet is only a point in time, because nobody can know how long the run will take: a ``once``
schedule gives its ``run_at``, a ``cron`` schedule is expanded with croniter (UTC, like the Hatchet
registration) over the requested range.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from croniter import CroniterError, croniter

from core.models.report_schedules import ReportSchedule
from core.models.schedules import WorkflowSchedule
from models.dashboard import DashboardCalendarEvent, DashboardScheduleCalendarResponse
from repositories.report_schedules_repository import ReportSchedulesRepository
from repositories.run_repository import RunRepository
from repositories.schedule_repository import ScheduleRepository

logger = logging.getLogger(__name__)

MAX_RANGE = timedelta(days=100)
MAX_OCCURRENCES_PER_SCHEDULE = 500
MAX_EVENTS_TOTAL = 2000


class CalendarRangeError(ValueError):
    """The requested calendar range is empty, reversed or longer than ``MAX_RANGE``."""


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _past_events(
    run_repo: RunRepository,
    schedule_repo: ScheduleRepository,
    user_id: int,
    start: datetime,
    until: datetime,
) -> list[DashboardCalendarEvent]:
    rows = run_repo.list_scheduled_runs_between(user_id, since=start, until=until)
    names = schedule_repo.names_by_id({run.schedule_id for run, _ in rows if run.schedule_id})
    return [
        DashboardCalendarEvent(
            id=f"run-{run.id}",
            kind="run",
            workflow_id=run.workflow_id,
            workflow_name=workflow_name,
            schedule_id=run.schedule_id,
            schedule_name=names.get(run.schedule_id) if run.schedule_id else None,
            start=_utc(run.started_at or run.created_at),
            end=_utc(run.finished_at) if run.finished_at else None,
            status=run.status,
            run_id=run.id,
        )
        for run, workflow_name in rows
    ]


def _planned_event(
    schedule: WorkflowSchedule, workflow_name: str, workflow_id: int, at: datetime
) -> DashboardCalendarEvent:
    return DashboardCalendarEvent(
        id=f"planned-{schedule.id}-{at.isoformat()}",
        kind="planned",
        workflow_id=workflow_id,
        workflow_name=workflow_name,
        schedule_id=schedule.id,
        schedule_name=schedule.name,
        start=at,
        end=None,
        status=None,
        run_id=None,
    )


def _occurrences(
    schedule: WorkflowSchedule | ReportSchedule, after: datetime, end: datetime
) -> tuple[list[datetime], bool]:
    """Fire times of one enabled schedule in (after, end] and whether the cap cut the list."""
    if schedule.schedule_type == "once":
        run_at = _utc(schedule.run_at) if schedule.run_at else None
        return ([run_at] if run_at and after < run_at <= end else []), False
    if not schedule.cron_expression:
        return [], False
    try:
        iterator = croniter(schedule.cron_expression, after)
        found: list[datetime] = []
        while True:
            moment = _utc(iterator.get_next(datetime))
            if moment > end:
                return found, False
            if len(found) == MAX_OCCURRENCES_PER_SCHEDULE:
                return found, True
            found.append(moment)
    except CroniterError, ValueError, TypeError:
        logger.warning(
            "Skipping schedule_id=%s in the calendar: bad cron_expression=%r",
            schedule.id,
            schedule.cron_expression,
        )
        return [], False


def _report_events(
    repo: ReportSchedulesRepository, start: datetime, end: datetime, now: datetime
) -> tuple[list[DashboardCalendarEvent], bool]:
    """Executions and planned fires of report schedules. Reports are shared by permission."""
    events = [
        DashboardCalendarEvent(
            id=f"report-run-{run.id}",
            kind="run",
            target="report",
            workflow_id=None,
            workflow_name=report_name,
            schedule_id=schedule.id,
            schedule_name=schedule.name,
            start=_utc(run.started_at),
            end=_utc(run.finished_at) if run.finished_at else None,
            status="pending" if run.status == "queued" else run.status,
            run_id=None,
        )
        for run, schedule, report_name in repo.list_runs_between(start, min(end, now))
    ]
    truncated = False
    if end <= now:
        return events, truncated
    for schedule, report_name in repo.list_with_report_name(enabled_only=True):
        fires, cut = _occurrences(schedule, max(start, now), end)
        truncated = truncated or cut
        events.extend(
            DashboardCalendarEvent(
                id=f"planned-report-{schedule.id}-{at.isoformat()}",
                kind="planned",
                target="report",
                workflow_id=None,
                workflow_name=report_name,
                schedule_id=schedule.id,
                schedule_name=schedule.name,
                start=at,
                end=None,
                status=None,
                run_id=None,
            )
            for at in fires
        )
    return events, truncated


def build_schedule_calendar(
    run_repo: RunRepository,
    schedule_repo: ScheduleRepository,
    user_id: int,
    start: datetime,
    end: datetime,
    now: datetime,
    report_repo: ReportSchedulesRepository | None = None,
    include_workflows: bool = True,
) -> DashboardScheduleCalendarResponse:
    """``report_repo`` is None for a user who may not read reports; ``include_workflows`` is
    False for one who may not read workflows and their runs."""
    start, end, now = _utc(start), _utc(end), _utc(now)
    if end <= start:
        raise CalendarRangeError("end must be after start")
    if end - start > MAX_RANGE:
        raise CalendarRangeError(f"the range may not be longer than {MAX_RANGE.days} days")

    events = (
        _past_events(run_repo, schedule_repo, user_id, start, min(end, now))
        if include_workflows
        else []
    )
    truncated = False
    if include_workflows and end > now:
        after = max(start, now)
        for schedule, workflow_name, _ in schedule_repo.list_enabled_with_workflow(user_id):
            fires, cut = _occurrences(schedule, after, end)
            truncated = truncated or cut
            events.extend(
                _planned_event(schedule, workflow_name, schedule.workflow_id, at) for at in fires
            )

    if report_repo is not None:
        report_events, cut = _report_events(report_repo, start, end, now)
        events.extend(report_events)
        truncated = truncated or cut

    events.sort(key=lambda event: (event.start, event.id))
    if len(events) > MAX_EVENTS_TOTAL:
        events, truncated = events[:MAX_EVENTS_TOTAL], True
    return DashboardScheduleCalendarResponse(
        range_start=start, range_end=end, truncated=truncated, events=events
    )

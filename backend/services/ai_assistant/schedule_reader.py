"""What is scheduled, for Ask the Net (doc/AI_TOOL_CHAIN.md §65).

Runs as the calling user with the rules of the Schedules page: workflow schedules need
``workflows:execute`` and cover the workflows the user may see; report schedules need
``reports:read``. Only names, timing and state leave the reader: no run input values and no
recipients. Each call opens its own short-lived session in a worker thread.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any, Protocol

from core.database import SessionLocal
from core.models.report_schedules import ReportSchedule
from core.models.schedules import WorkflowSchedule
from repositories.report_schedules_repository import ReportSchedulesRepository
from repositories.schedule_repository import ScheduleRepository
from services.auth.rbac_service import RBACService
from services.dashboard.dashboard_service import compute_next_run


class ScheduleAccessError(Exception):
    """The calling user may not see these schedules."""


class ScheduleReader(Protocol):
    async def list_schedules(self) -> list[dict[str, Any]]: ...


def _next_run(schedule: WorkflowSchedule | ReportSchedule) -> datetime | None:
    """``None`` for a switched-off schedule and for a one-time one whose time has passed (it can
    stay enabled, for example while the engine is down)."""
    when = compute_next_run(schedule) if schedule.enabled else None
    if when is None:
        return None
    aware = when if when.tzinfo else when.replace(tzinfo=UTC)
    return when if aware > datetime.now(UTC) else None


def _view(schedule: WorkflowSchedule | ReportSchedule) -> dict[str, Any]:
    return {
        "id": schedule.id,
        "name": schedule.name,
        "schedule_type": schedule.schedule_type,
        "cron_expression": schedule.cron_expression,
        "run_at": schedule.run_at,
        "enabled": schedule.enabled,
        "last_triggered_at": schedule.last_triggered_at,
        "next_run_at": _next_run(schedule),
    }


def _require(db: Any, user_id: int, resource: str, action: str) -> None:
    if not RBACService(db).has_permission(user_id, resource, action):
        raise ScheduleAccessError


class DbWorkflowScheduleReader:
    def __init__(self, user_id: int) -> None:
        self._user_id = user_id

    async def list_schedules(self) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._list)

    def _list(self) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            _require(db, self._user_id, "workflows", "execute")
            rows = ScheduleRepository(db).list_visible(self._user_id)
            return [
                {**_view(schedule), "workflow_id": schedule.workflow_id, "workflow": name}
                for schedule, name in rows
            ]


class DbReportScheduleReader:
    def __init__(self, user_id: int) -> None:
        self._user_id = user_id

    async def list_schedules(self) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._list)

    def _list(self) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            _require(db, self._user_id, "reports", "read")
            repo = ReportSchedulesRepository(db)
            rows = repo.list_with_report_name()
            statuses = repo.last_status_by_schedule([schedule.id for schedule, _ in rows])
            return [
                {
                    **_view(schedule),
                    "report": name,
                    "last_status": statuses.get(schedule.id),
                    "delivery": [
                        channel for channel in ("email", "mattermost") if getattr(schedule, channel)
                    ],
                }
                for schedule, name in rows
            ]

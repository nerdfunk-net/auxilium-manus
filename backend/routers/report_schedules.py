"""Scheduled reports (doc/SCHEDULES.md)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from core.auth import get_current_user, require_permission
from core.database import get_db
from core.models.users import User
from core.rate_limit import rate_limited
from models.report_schedules import (
    ReportScheduleCreate,
    ReportScheduleResponse,
    ReportScheduleRunResponse,
    ReportScheduleUpdate,
)
from services.reports.scheduling.schedule_service import ReportScheduleService

router = APIRouter(
    prefix="/report-schedules",
    tags=["report-schedules"],
    dependencies=[Depends(get_current_user)],
)

_READ = Depends(require_permission("reports", "read"))
_WRITE = Depends(require_permission("reports", "write"))
_RUN_BUDGET = Depends(rate_limited("report-schedule-run", attempts=10, window_seconds=60))


def _service(db: Session = Depends(get_db)) -> ReportScheduleService:
    return ReportScheduleService(db)


@router.get("", response_model=list[ReportScheduleResponse], dependencies=[_READ])
def list_report_schedules(
    current_user: User = Depends(get_current_user),
    service: ReportScheduleService = Depends(_service),
):
    return service.list_schedules(current_user.id)


@router.post(
    "",
    response_model=ReportScheduleResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[_WRITE],
)
def create_report_schedule(
    body: ReportScheduleCreate,
    current_user: User = Depends(get_current_user),
    service: ReportScheduleService = Depends(_service),
):
    return service.create(body, current_user.id)


@router.put("/{schedule_id}", response_model=ReportScheduleResponse, dependencies=[_WRITE])
def update_report_schedule(
    schedule_id: int,
    body: ReportScheduleUpdate,
    current_user: User = Depends(get_current_user),
    service: ReportScheduleService = Depends(_service),
):
    return service.update(schedule_id, body, current_user.id)


@router.delete("/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[_WRITE])
def delete_report_schedule(
    schedule_id: int,
    current_user: User = Depends(get_current_user),
    service: ReportScheduleService = Depends(_service),
) -> Response:
    service.delete(schedule_id, current_user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{schedule_id}/run",
    response_model=ReportScheduleRunResponse,
    dependencies=[_WRITE, _RUN_BUDGET],
)
def run_report_schedule(
    schedule_id: int,
    current_user: User = Depends(get_current_user),
    service: ReportScheduleService = Depends(_service),
):
    return service.run_now(schedule_id, current_user.id)


@router.get(
    "/{schedule_id}/runs",
    response_model=list[ReportScheduleRunResponse],
    dependencies=[_READ],
)
def list_report_schedule_runs(
    schedule_id: int,
    current_user: User = Depends(get_current_user),
    service: ReportScheduleService = Depends(_service),
):
    return service.list_runs(schedule_id, current_user.id)

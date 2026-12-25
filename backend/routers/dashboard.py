from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from core.auth import get_current_user, require_any_permission, require_permission
from core.database import get_db
from core.models.users import User
from models.dashboard import (
    DashboardDeviceDataKeysResponse,
    DashboardDeviceDataPathsResponse,
    DashboardDeviceDataResponse,
    DashboardNotificationListResponse,
    DashboardRecentRunsResponse,
    DashboardRunKpisResponse,
    DashboardRunsStatusTimeseriesResponse,
    DashboardRunsTimeseriesResponse,
    DashboardScheduleCalendarResponse,
    DashboardScheduleListResponse,
    DeviceDataMode,
    RunsGranularity,
    RunsRange,
)
from models.user_preferences import DashboardLayoutResponse, DashboardLayoutUpdate
from services.auth.rbac_service import RBACService
from services.dashboard.dashboard_service import DashboardService
from services.dashboard.schedule_calendar import CalendarRangeError
from services.users.user_preference_service import UserPreferenceService

router = APIRouter(
    prefix="/dashboard",
    tags=["dashboard"],
    dependencies=[Depends(get_current_user)],
)


def _preference_service(db: Session = Depends(get_db)) -> UserPreferenceService:
    return UserPreferenceService(db)


def _dashboard_service(db: Session = Depends(get_db)) -> DashboardService:
    return DashboardService(db)


@router.get("/layout", response_model=DashboardLayoutResponse)
def get_dashboard_layout(
    current_user: User = Depends(get_current_user),
    service: UserPreferenceService = Depends(_preference_service),
) -> DashboardLayoutResponse:
    return service.get_dashboard_layout(current_user.id)


@router.put("/layout", response_model=DashboardLayoutResponse)
def update_dashboard_layout(
    body: DashboardLayoutUpdate,
    current_user: User = Depends(get_current_user),
    service: UserPreferenceService = Depends(_preference_service),
) -> DashboardLayoutResponse:
    return service.update_dashboard_layout(current_user.id, body)


@router.get(
    "/schedules",
    response_model=DashboardScheduleListResponse,
    dependencies=[Depends(require_permission("workflows", "read"))],
)
def get_dashboard_schedules(
    current_user: User = Depends(get_current_user),
    service: DashboardService = Depends(_dashboard_service),
) -> DashboardScheduleListResponse:
    return service.list_schedules(current_user.id)


@router.get(
    "/recent-runs",
    response_model=DashboardRecentRunsResponse,
    dependencies=[Depends(require_permission("workflow_runs", "read"))],
)
def get_dashboard_recent_runs(
    limit: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    service: DashboardService = Depends(_dashboard_service),
) -> DashboardRecentRunsResponse:
    return service.list_recent_runs(current_user.id, limit=limit)


@router.get(
    "/notifications",
    response_model=DashboardNotificationListResponse,
    dependencies=[Depends(require_permission("workflow_runs", "read"))],
)
def get_dashboard_notifications(
    limit: int = Query(10, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    service: DashboardService = Depends(_dashboard_service),
) -> DashboardNotificationListResponse:
    return service.list_notifications(current_user.id, limit=limit)


@router.get(
    "/runs-timeseries",
    response_model=DashboardRunsTimeseriesResponse,
    dependencies=[Depends(require_permission("workflow_runs", "read"))],
)
def get_dashboard_runs_timeseries(
    granularity: RunsGranularity = Query("day"),
    range: RunsRange = Query("30d"),  # noqa: A002 - public query parameter name
    current_user: User = Depends(get_current_user),
    service: DashboardService = Depends(_dashboard_service),
) -> DashboardRunsTimeseriesResponse:
    return service.runs_timeseries(current_user.id, granularity, range)


@router.get(
    "/run-kpis",
    response_model=DashboardRunKpisResponse,
    dependencies=[Depends(require_permission("workflow_runs", "read"))],
)
def get_dashboard_run_kpis(
    range: RunsRange = Query("7d"),  # noqa: A002 - public query parameter name
    current_user: User = Depends(get_current_user),
    service: DashboardService = Depends(_dashboard_service),
) -> DashboardRunKpisResponse:
    return service.run_kpis(current_user.id, range)


@router.get(
    "/schedule-calendar",
    response_model=DashboardScheduleCalendarResponse,
    dependencies=[Depends(require_any_permission([("workflows", "read"), ("reports", "read")]))],
)
def get_dashboard_schedule_calendar(
    start: datetime = Query(...),
    end: datetime = Query(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    service: DashboardService = Depends(_dashboard_service),
) -> DashboardScheduleCalendarResponse:
    # Each kind of schedule is shown only to a user who may read it.
    rbac = RBACService(db)
    include_reports = rbac.has_permission(current_user.id, "reports", "read")
    include_workflows = rbac.has_permission(
        current_user.id, "workflows", "read"
    ) and rbac.has_permission(current_user.id, "workflow_runs", "read")
    if not (include_reports or include_workflows):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Permission denied")
    try:
        return service.schedule_calendar(
            current_user.id,
            start,
            end,
            include_reports=include_reports,
            include_workflows=include_workflows,
        )
    except CalendarRangeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@router.get(
    "/runs-status-timeseries",
    response_model=DashboardRunsStatusTimeseriesResponse,
    dependencies=[Depends(require_permission("workflow_runs", "read"))],
)
def get_dashboard_runs_status_timeseries(
    granularity: RunsGranularity = Query("day"),
    range: RunsRange = Query("30d"),  # noqa: A002 - public query parameter name
    current_user: User = Depends(get_current_user),
    service: DashboardService = Depends(_dashboard_service),
) -> DashboardRunsStatusTimeseriesResponse:
    return service.runs_status_timeseries(current_user.id, granularity, range)


@router.get(
    "/device-data/keys",
    response_model=DashboardDeviceDataKeysResponse,
    dependencies=[Depends(require_permission("workflow_runs", "read"))],
)
def get_dashboard_device_data_keys(
    service: DashboardService = Depends(_dashboard_service),
) -> DashboardDeviceDataKeysResponse:
    return service.device_data_keys()


@router.get(
    "/device-data/paths",
    response_model=DashboardDeviceDataPathsResponse,
    dependencies=[Depends(require_permission("workflow_runs", "read"))],
)
def get_dashboard_device_data_paths(
    storage_key: str = Query(..., min_length=1, max_length=255),
    service: DashboardService = Depends(_dashboard_service),
) -> DashboardDeviceDataPathsResponse:
    return service.device_data_paths(storage_key)


@router.get(
    "/device-data",
    response_model=DashboardDeviceDataResponse,
    dependencies=[Depends(require_permission("workflow_runs", "read"))],
)
def get_dashboard_device_data(
    storage_key: str = Query(..., min_length=1, max_length=255),
    mode: DeviceDataMode = Query("count_by_value"),
    attribute_path: str = Query("", max_length=255),
    match_value: str | None = Query(None, max_length=255),
    device_name: str | None = Query(None, max_length=255),
    service: DashboardService = Depends(_dashboard_service),
) -> DashboardDeviceDataResponse:
    return service.device_data(
        storage_key=storage_key,
        mode=mode,
        attribute_path=attribute_path,
        match_value=match_value,
        device_name=device_name,
    )

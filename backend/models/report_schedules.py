"""API and storage models of report schedules (doc/SCHEDULES.md)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from models.mail import MAX_RECIPIENTS, clean_address
from models.schedules import ScheduleType

ExecutionStatus = Literal["queued", "running", "success", "failed"]
ExecutionTrigger = Literal["schedule", "manual"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EmailDelivery(_Strict):
    """The report text is always the body; PDF and CSV are attached on request."""

    to: list[str] = Field(min_length=1, max_length=MAX_RECIPIENTS)
    subject: str | None = Field(default=None, max_length=200)
    message: str | None = Field(default=None, max_length=2000)
    attach_pdf: bool = True
    attach_csv: bool = False

    @field_validator("to")
    @classmethod
    def _recipients(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(clean_address(item) for item in value))

    @field_validator("subject")
    @classmethod
    def _subject(cls, value: str | None) -> str | None:
        value = (value or "").strip()
        if "\r" in value or "\n" in value:
            raise ValueError("subject must be a single line")
        return value or None


class MattermostDelivery(_Strict):
    """An announcement only: the report itself never goes to a channel."""

    mattermost_source_id: str = Field(min_length=1, max_length=255)
    team_name: str = Field(min_length=1, max_length=255)
    channel_name: str = Field(min_length=1, max_length=255)
    # {report_name} and {generated_at} are replaced.
    message: str = Field(min_length=1, max_length=4000)


class ReportScheduleCreate(_Strict):
    definition_id: int = Field(ge=1)
    name: str | None = Field(default=None, max_length=120)
    schedule_type: ScheduleType
    cron_expression: str | None = None
    run_at: datetime | None = None
    enabled: bool = True
    email: EmailDelivery | None = None
    mattermost: MattermostDelivery | None = None


class ReportScheduleUpdate(_Strict):
    """Omitted fields stay; ``email`` / ``mattermost`` sent as null are removed."""

    definition_id: int | None = Field(default=None, ge=1)
    name: str | None = Field(default=None, max_length=120)
    schedule_type: ScheduleType | None = None
    cron_expression: str | None = None
    run_at: datetime | None = None
    enabled: bool | None = None
    email: EmailDelivery | None = None
    mattermost: MattermostDelivery | None = None


class EmailDeliveryView(BaseModel):
    """``to``, ``subject`` and ``message`` are empty for a reader without ``reports:write``."""

    to: list[str]
    subject: str | None
    message: str | None
    attach_pdf: bool
    attach_csv: bool


class ReportScheduleResponse(BaseModel):
    id: int
    definition_id: int
    report_name: str
    name: str | None
    schedule_type: ScheduleType
    cron_expression: str | None
    run_at: datetime | None
    enabled: bool
    email: EmailDeliveryView | None
    mattermost: MattermostDelivery | None
    # The caller is the creator or an administrator.
    can_manage: bool
    last_triggered_at: datetime | None
    last_status: ExecutionStatus | None = None
    created_at: datetime
    updated_at: datetime


class ReportScheduleRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: ExecutionStatus
    trigger: ExecutionTrigger
    snapshot_id: int | None
    emailed: bool
    posted: bool
    error: str | None
    started_at: datetime
    finished_at: datetime | None

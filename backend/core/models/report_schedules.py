"""Scheduled reports: when a report is generated and where it goes (doc/SCHEDULES.md)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from core.models.base import Base


class ReportSchedule(Base):
    __tablename__ = "report_schedules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    definition_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("report_definitions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # cron | once
    schedule_type: Mapped[str] = mapped_column(String(10), nullable=False)
    cron_expression: Mapped[str | None] = mapped_column(String(120), nullable=True)
    run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # ``models.report_schedules.EmailDelivery`` / ``MattermostDelivery`` dumps; NULL = not used.
    email: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    mattermost: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    hatchet_cron_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    hatchet_scheduled_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_triggered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The "run as" user: the report is generated and delivered with their permissions.
    created_by_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ReportScheduleRun(Base):
    """One execution of a report schedule: the only record of why a report was not delivered."""

    __tablename__ = "report_schedule_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    schedule_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("report_schedules.id", ondelete="CASCADE"), nullable=False
    )
    # queued | running | success | failed
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    # schedule | manual
    trigger: Mapped[str] = mapped_column(String(10), nullable=False)
    # Set for fires: a second delivery of the same engine run finds it taken and does nothing.
    engine_run_id: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True)
    snapshot_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("report_snapshots.id", ondelete="SET NULL"), nullable=True
    )
    emailed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    posted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("idx_report_schedule_runs_schedule", "schedule_id", "started_at"),)

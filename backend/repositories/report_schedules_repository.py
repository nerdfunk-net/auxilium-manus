from __future__ import annotations

from collections.abc import Collection
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.models.report_definitions import ReportDefinition
from core.models.report_schedules import ReportSchedule, ReportScheduleRun
from repositories.updates import apply_updates

_UPDATABLE_FIELDS = frozenset(
    {
        "definition_id",
        "name",
        "schedule_type",
        "cron_expression",
        "run_at",
        "enabled",
        "email",
        "mattermost",
    }
)
_ACTIVE = ("queued", "running")
_FINISHED = ("success", "failed")


class ReportSchedulesRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    # -- schedules ------------------------------------------------------------------------

    def get(self, schedule_id: int) -> ReportSchedule | None:
        return self.db.get(ReportSchedule, schedule_id)

    def list_with_report_name(
        self, *, enabled_only: bool = False
    ) -> list[tuple[ReportSchedule, str]]:
        stmt = (
            select(ReportSchedule, ReportDefinition.name)
            .join(ReportDefinition, ReportSchedule.definition_id == ReportDefinition.id)
            .order_by(ReportSchedule.created_at.desc(), ReportSchedule.id.desc())
        )
        if enabled_only:
            stmt = stmt.where(ReportSchedule.enabled.is_(True))
        return [(row[0], row[1]) for row in self.db.execute(stmt)]

    def list_by_creator(self, user_id: int) -> list[ReportSchedule]:
        stmt = select(ReportSchedule).where(ReportSchedule.created_by_id == user_id)
        return list(self.db.scalars(stmt))

    def list_by_definition(self, definition_id: int) -> list[ReportSchedule]:
        stmt = select(ReportSchedule).where(ReportSchedule.definition_id == definition_id)
        return list(self.db.scalars(stmt))

    def create(self, **fields: Any) -> ReportSchedule:
        schedule = ReportSchedule(**fields)
        self.db.add(schedule)
        self.db.commit()
        self.db.refresh(schedule)
        return schedule

    def update(self, schedule: ReportSchedule, **fields: Any) -> ReportSchedule:
        """Also forgets the Hatchet ids: every edit registers a new trigger."""
        apply_updates(schedule, fields, _UPDATABLE_FIELDS)
        schedule.hatchet_cron_id = None
        schedule.hatchet_scheduled_id = None
        self.db.commit()
        self.db.refresh(schedule)
        return schedule

    def set_hatchet_ids(
        self, schedule: ReportSchedule, cron_id: str | None, scheduled_id: str | None
    ) -> None:
        schedule.hatchet_cron_id = cron_id
        schedule.hatchet_scheduled_id = scheduled_id
        self.db.commit()
        self.db.refresh(schedule)

    def mark_triggered(self, schedule: ReportSchedule, *, disable: bool) -> None:
        schedule.last_triggered_at = datetime.now(UTC)
        if disable:
            schedule.enabled = False
            schedule.hatchet_cron_id = None
            schedule.hatchet_scheduled_id = None
        self.db.commit()

    def disable(self, schedule: ReportSchedule, *, forget_trigger: bool) -> None:
        """Switch off. The Hatchet ids are kept when the trigger could not be removed, so that
        the next edit removes it."""
        schedule.enabled = False
        if forget_trigger:
            schedule.hatchet_cron_id = None
            schedule.hatchet_scheduled_id = None
        self.db.commit()

    def delete(self, schedule: ReportSchedule) -> None:
        self.db.execute(
            delete(ReportScheduleRun).where(ReportScheduleRun.schedule_id == schedule.id)
        )
        self.db.delete(schedule)
        self.db.commit()

    # -- executions -----------------------------------------------------------------------

    def get_run(self, run_id: int) -> ReportScheduleRun | None:
        return self.db.get(ReportScheduleRun, run_id)

    def create_run(
        self, schedule_id: int, *, trigger: str, engine_run_id: str | None = None
    ) -> ReportScheduleRun | None:
        """A queued execution; ``None`` when ``engine_run_id`` is already taken (a duplicate)."""
        run = ReportScheduleRun(
            schedule_id=schedule_id,
            status="queued",
            trigger=trigger,
            engine_run_id=engine_run_id,
            started_at=datetime.now(UTC),
        )
        self.db.add(run)
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            return None
        self.db.refresh(run)
        return run

    def claim_run(self, run_id: int, schedule_id: int, engine_run_id: str) -> bool:
        """``queued`` -> ``running``, atomically; False when somebody else already has it."""
        result = self.db.execute(
            update(ReportScheduleRun)
            .where(
                ReportScheduleRun.id == run_id,
                ReportScheduleRun.schedule_id == schedule_id,
                ReportScheduleRun.status == "queued",
            )
            .values(status="running", engine_run_id=engine_run_id)
        )
        self.db.commit()
        return result.rowcount == 1

    def fail_active_runs(
        self,
        error: str,
        *,
        schedule_id: int | None = None,
        engine_run_id: str | None = None,
        run_id: int | None = None,
        except_run_id: int | None = None,
        queued_only: bool = False,
    ) -> None:
        """Close unfinished executions selected by the given ids (at least one is required)."""
        conditions = []
        if schedule_id is not None:
            conditions.append(ReportScheduleRun.schedule_id == schedule_id)
        if engine_run_id is not None:
            conditions.append(ReportScheduleRun.engine_run_id == engine_run_id)
        if run_id is not None:
            conditions.append(ReportScheduleRun.id == run_id)
        if not conditions:
            raise ValueError("fail_active_runs needs a selector")
        if except_run_id is not None:
            conditions.append(ReportScheduleRun.id != except_run_id)
        statuses = ("running",) if except_run_id is not None else _ACTIVE
        if queued_only:
            statuses = ("queued",)
        self.db.execute(
            update(ReportScheduleRun)
            .where(*conditions, ReportScheduleRun.status.in_(statuses))
            .values(status="failed", error=error, finished_at=datetime.now(UTC))
        )
        self.db.commit()

    def finish_run(
        self,
        run_id: int,
        *,
        status: str,
        snapshot_id: int | None = None,
        emailed: bool = False,
        posted: bool = False,
        error: str | None = None,
    ) -> None:
        """Close a running execution; one that was already closed (timeout) stays as it is."""
        self.db.execute(
            update(ReportScheduleRun)
            .where(ReportScheduleRun.id == run_id, ReportScheduleRun.status == "running")
            .values(
                status=status,
                snapshot_id=snapshot_id,
                emailed=emailed,
                posted=posted,
                error=error,
                finished_at=datetime.now(UTC),
            )
        )
        self.db.commit()

    def list_runs(self, schedule_id: int, limit: int) -> list[ReportScheduleRun]:
        stmt = (
            select(ReportScheduleRun)
            .where(ReportScheduleRun.schedule_id == schedule_id)
            .order_by(ReportScheduleRun.id.desc())
            .limit(limit)
        )
        return list(self.db.scalars(stmt))

    def last_status_by_schedule(self, schedule_ids: Collection[int]) -> dict[int, str]:
        if not schedule_ids:
            return {}
        rows = self.db.execute(
            select(ReportScheduleRun.schedule_id, ReportScheduleRun.status)
            .where(ReportScheduleRun.schedule_id.in_(tuple(schedule_ids)))
            .order_by(ReportScheduleRun.id.asc())
        )
        return {row[0]: row[1] for row in rows}

    def list_runs_between(
        self, since: datetime, until: datetime
    ) -> list[tuple[ReportScheduleRun, ReportSchedule, str]]:
        stmt = (
            select(ReportScheduleRun, ReportSchedule, ReportDefinition.name)
            .join(ReportSchedule, ReportScheduleRun.schedule_id == ReportSchedule.id)
            .join(ReportDefinition, ReportSchedule.definition_id == ReportDefinition.id)
            .where(ReportScheduleRun.started_at >= since, ReportScheduleRun.started_at <= until)
        )
        return [(row[0], row[1], row[2]) for row in self.db.execute(stmt)]

    def prune_runs(self, schedule_id: int, keep: int) -> None:
        """Keep the newest ``keep`` finished executions; open ones are never deleted."""
        finished = (
            ReportScheduleRun.schedule_id == schedule_id,
            ReportScheduleRun.status.in_(_FINISHED),
        )
        kept = (
            select(ReportScheduleRun.id)
            .where(*finished)
            .order_by(ReportScheduleRun.id.desc())
            .limit(keep)
        )
        self.db.execute(
            delete(ReportScheduleRun).where(*finished, ReportScheduleRun.id.not_in(kept))
        )
        self.db.commit()

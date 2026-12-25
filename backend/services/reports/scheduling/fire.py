"""What happens between a trigger arriving and the report being generated."""

from __future__ import annotations

import logging
from collections.abc import Callable

from sqlalchemy.orm import Session

from core.models.report_schedules import ReportSchedule
from hatchet.client import hatchet
from repositories.report_definitions_repository import ReportDefinitionsRepository
from repositories.report_schedules_repository import ReportSchedulesRepository
from services.execution import hatchet_triggers
from services.reports.scheduling.authorization import schedule_denial

logger = logging.getLogger(__name__)

_STALE = "The execution was interrupted"


def _denial(db: Session, schedule: ReportSchedule) -> str | None:
    definition = ReportDefinitionsRepository(db).get(schedule.definition_id)
    if definition is None:
        return "its report no longer exists"
    return schedule_denial(
        db,
        schedule.created_by_id,
        definition.sections,
        email=schedule.email,
        mattermost=schedule.mattermost,
    )


def _disable(repository: ReportSchedulesRepository, schedule: ReportSchedule) -> None:
    """Switch off and remove the engine trigger: a left-over cron would fire a second time once
    the schedule is enabled again."""
    removed = hatchet_triggers.delete_trigger(
        hatchet,
        schedule.hatchet_cron_id,
        schedule.hatchet_scheduled_id,
        best_effort=True,
        label=f"report_schedule_id={schedule.id}",
    )
    repository.disable(schedule, forget_trigger=removed)


def prepare_execution(
    session_factory: Callable[[], Session],
    *,
    schedule_id: int,
    execution_id: int | None,
    engine_run_id: str,
) -> int | None:
    """The claimed execution to run, or ``None`` when there is nothing to do.

    The creator's permissions are read again at every fire: a creator who lost one gets the
    schedule switched off, and the execution records why.
    """
    with session_factory() as db:
        repository = ReportSchedulesRepository(db)
        schedule = repository.get(schedule_id)
        if schedule is None:
            return None
        if execution_id is None:
            if not schedule.enabled:
                return None
            created = repository.create_run(
                schedule_id, trigger="schedule", engine_run_id=engine_run_id
            )
            if created is None:
                logger.warning("Duplicate delivery ignored schedule_id=%s", schedule_id)
                return None
            run_id = created.id
        else:
            run_id = execution_id
        if not repository.claim_run(run_id, schedule_id, engine_run_id):
            logger.warning("Execution already taken run_id=%s", run_id)
            return None
        # Only one execution per schedule runs at a time, so any other open one is a leftover.
        repository.fail_active_runs(_STALE, schedule_id=schedule_id, except_run_id=run_id)

        denial = _denial(db, schedule)
        if denial is not None:
            repository.finish_run(run_id, status="failed", error=f"Not run: {denial}")
        if denial is not None and schedule.enabled:
            _disable(repository, schedule)
        if execution_id is None:
            repository.mark_triggered(schedule, disable=schedule.schedule_type == "once")
        if denial is not None:
            logger.warning("Report schedule %s disabled: %s", schedule_id, denial)
            return None
        return run_id

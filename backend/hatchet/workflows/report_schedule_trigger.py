"""Hatchet workflow of a report schedule: cron / one-time fires and "Run now".

One execution per schedule at a time (later ones wait in the queue). No retries: a retry could
mail a report twice.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from hatchet_sdk import ConcurrencyStrategy, Context
from pydantic import BaseModel

from hatchet.client import hatchet

logger = logging.getLogger(__name__)

_INTERRUPTED = "The execution was interrupted"


class ReportScheduleTriggerInput(BaseModel):
    schedule_id: int
    # Set for "Run now", whose row already exists; a fire creates its own.
    execution_id: int | None = None


workflow = hatchet.workflow(
    name="ReportScheduleTrigger",
    input_validator=ReportScheduleTriggerInput,
    concurrency=ConcurrencyStrategy(
        expression="string(input.schedule_id)",
        max_runs=1,
        strategy="GROUP_ROUND_ROBIN",
    ),
)


# The timeout is twice the delivery window (services/reports/scheduling/delivery.py): when the
# engine gives up and frees the slot, an abandoned thread can no longer send anything.
@workflow.task(
    name="deliver",
    execution_timeout=timedelta(minutes=20),
    schedule_timeout=timedelta(hours=2),
)
async def deliver(input: ReportScheduleTriggerInput, ctx: Context) -> dict:
    from core.database import SessionLocal
    from services.reports.scheduling.delivery import execute_run
    from services.reports.scheduling.fire import prepare_execution

    run_id = prepare_execution(
        SessionLocal,
        schedule_id=input.schedule_id,
        execution_id=input.execution_id,
        engine_run_id=str(ctx.workflow_run_id),
    )
    if run_id is None:
        return {"skipped": True}
    status = await execute_run(SessionLocal, schedule_id=input.schedule_id, run_id=run_id)
    return {"execution_id": run_id, "status": status}


@workflow.on_failure_task(name="fail_execution", execution_timeout=timedelta(seconds=30))
async def fail_execution(input: ReportScheduleTriggerInput, ctx: Context) -> dict:
    """Covers the task timeout and a failure before the claim: no row may stay open."""
    from core.database import SessionLocal
    from repositories.report_schedules_repository import ReportSchedulesRepository

    with SessionLocal() as db:
        repository = ReportSchedulesRepository(db)
        repository.fail_active_runs(_INTERRUPTED, engine_run_id=str(ctx.workflow_run_id))
        if input.execution_id is not None:
            # "Run now" that failed before the claim has no engine_run_id yet.
            repository.fail_active_runs(_INTERRUPTED, run_id=input.execution_id, queued_only=True)
    return {}

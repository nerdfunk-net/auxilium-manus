"""CRUD, "Run now" and history of report schedules.

Reports are shared by permission, so every ``reports:read`` holder sees every schedule. Only the
creator (or an administrator, logged) edits, deletes or runs one, because it runs as its creator.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from core.domain_exceptions import AccessDeniedError, NotFoundError, ValidationFailedError
from core.models.report_definitions import ReportDefinition
from core.models.report_schedules import ReportSchedule
from hatchet.client import hatchet
from models.report_schedules import (
    ReportScheduleCreate,
    ReportScheduleResponse,
    ReportScheduleRunResponse,
    ReportScheduleUpdate,
)
from repositories.report_definitions_repository import ReportDefinitionsRepository
from repositories.report_schedules_repository import ReportSchedulesRepository
from services.auth.rbac_service import RBACService
from services.execution import hatchet_triggers
from services.execution.dispatch_breaker import dispatch_breaker
from services.mail.mail_service import MailService
from services.mail.recipients import disallowed_recipients
from services.reports.scheduling.authorization import schedule_denial

logger = logging.getLogger(__name__)

_WORKFLOW_NAME = "ReportScheduleTrigger"
_ENGINE_DOWN = "Workflow execution engine unavailable"
_HIDDEN_ERROR = "Failed. The reason is shown to users who may write reports."


class ReportScheduleService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = ReportSchedulesRepository(db)
        self.definitions = ReportDefinitionsRepository(db)

    # -- reads ----------------------------------------------------------------------------

    def list_schedules(self, user_id: int) -> list[ReportScheduleResponse]:
        rows = self.repo.list_with_report_name()
        statuses = self.repo.last_status_by_schedule([schedule.id for schedule, _ in rows])
        rbac = RBACService(self.db)
        detailed = rbac.has_permission(user_id, "reports", "write")
        is_admin = rbac.has_role(user_id, "admin")
        return [
            self._response(
                s,
                name,
                statuses.get(s.id),
                can_manage=is_admin or s.created_by_id == user_id,
                detailed=detailed,
            )
            for s, name in rows
        ]

    def list_runs(self, schedule_id: int, user_id: int) -> list[ReportScheduleRunResponse]:
        self._get(schedule_id)
        runs = self.repo.list_runs(schedule_id, limit=50)
        responses = [ReportScheduleRunResponse.model_validate(run) for run in runs]
        if RBACService(self.db).has_permission(user_id, "reports", "write"):
            return responses
        return [r.model_copy(update={"error": _HIDDEN_ERROR}) if r.error else r for r in responses]

    # -- writes ---------------------------------------------------------------------------

    def create(self, data: ReportScheduleCreate, user_id: int) -> ReportScheduleResponse:
        definition = self._definition(data.definition_id)
        hatchet_triggers.validate_timing(data.schedule_type, data.cron_expression, data.run_at)
        fields = data.model_dump(mode="json", exclude={"run_at"})
        self._check_delivery(fields["email"])
        if data.enabled:
            self._assert_may_run(user_id, definition, fields["email"], fields["mattermost"])
        # Stored disabled: a disabled row can never fire, so a failed registration below
        # leaves nothing active behind.
        schedule = self.repo.create(
            **{**fields, "enabled": False}, run_at=data.run_at, created_by_id=user_id
        )
        try:
            schedule.enabled = data.enabled
            self._register(schedule)
        except Exception:
            self.db.rollback()
            self.repo.delete(schedule)
            raise
        logger.info("Created report schedule id=%s user_id=%s", schedule.id, user_id)
        return self._response(schedule, definition.name, None, can_manage=True)

    def update(
        self, schedule_id: int, data: ReportScheduleUpdate, user_id: int
    ) -> ReportScheduleResponse:
        schedule = self._get(schedule_id)
        self._assert_owner(schedule, user_id, "change")
        changes = self._changes(data)
        merged = {
            key: changes.get(key, getattr(schedule, key))
            for key in (
                "definition_id",
                "schedule_type",
                "cron_expression",
                "run_at",
                "enabled",
                "email",
                "mattermost",
            )
        }
        definition = self._definition(merged["definition_id"])
        if "email" in changes:
            self._check_delivery(changes["email"])
        if merged["enabled"]:  # switching a schedule off is never blocked
            self._assert_may_run(
                schedule.created_by_id, definition, merged["email"], merged["mattermost"]
            )
        timing = {"schedule_type", "cron_expression", "run_at"} & changes.keys()
        if timing or (changes.get("enabled") is True and not schedule.enabled):
            hatchet_triggers.validate_timing(
                merged["schedule_type"], merged["cron_expression"], merged["run_at"]
            )
        old = (schedule.hatchet_cron_id, schedule.hatchet_scheduled_id)
        schedule = self.repo.update(schedule, **changes)
        try:
            self._register(schedule, name_suffix=f"-{uuid.uuid4().hex[:8]}")
        except Exception:
            self.repo.update(schedule, enabled=False)
            self._delete_entry(*old, schedule_id=schedule_id, best_effort=True)
            raise
        self._delete_entry(*old, schedule_id=schedule_id, best_effort=True)
        status = self.repo.last_status_by_schedule([schedule.id]).get(schedule.id)
        return self._response(schedule, definition.name, status, can_manage=True)

    def delete(self, schedule_id: int, user_id: int) -> None:
        schedule = self._get(schedule_id)
        self._assert_owner(schedule, user_id, "delete")
        self._remove(schedule)
        logger.info("Deleted report schedule id=%s user_id=%s", schedule_id, user_id)

    def run_now(self, schedule_id: int, user_id: int) -> ReportScheduleRunResponse:
        """Queue one execution, as the creator. The schedule itself is left alone."""
        schedule = self._get(schedule_id)
        self._assert_owner(schedule, user_id, "run")
        definition = self._definition(schedule.definition_id)
        self._assert_may_run(
            schedule.created_by_id, definition, schedule.email, schedule.mattermost
        )
        run = self.repo.create_run(schedule_id, trigger="manual")
        if run is None:  # only an engine_run_id can collide, and there is none yet
            raise ValidationFailedError("The execution could not be created")
        self._dispatch(schedule_id, run.id)
        self.db.refresh(run)
        return ReportScheduleRunResponse.model_validate(run)

    # -- cleanup, called when a user or a report goes away ---------------------------------

    def disable_for_user(self, user_id: int) -> None:
        for schedule in self.repo.list_by_creator(user_id):
            self._delete_entry(
                schedule.hatchet_cron_id,
                schedule.hatchet_scheduled_id,
                schedule_id=schedule.id,
                best_effort=False,
            )
            self.repo.update(schedule, enabled=False)

    def delete_for_user(self, user_id: int) -> None:
        for schedule in self.repo.list_by_creator(user_id):
            self._remove(schedule)

    def delete_for_definition(self, definition_id: int) -> None:
        for schedule in self.repo.list_by_definition(definition_id):
            self._remove(schedule)

    # -- helpers --------------------------------------------------------------------------

    def _get(self, schedule_id: int) -> ReportSchedule:
        schedule = self.repo.get(schedule_id)
        if schedule is None:
            raise NotFoundError("Schedule not found")
        return schedule

    def _definition(self, definition_id: int) -> ReportDefinition:
        definition = self.definitions.get(definition_id)
        if definition is None:
            raise NotFoundError("Report not found")
        return definition

    def _assert_owner(self, schedule: ReportSchedule, user_id: int, verb: str) -> None:
        if schedule.created_by_id == user_id:
            return
        if RBACService(self.db).has_role(user_id, "admin"):
            logger.warning(
                "report_schedule_admin_override user_id=%s schedule_id=%s", user_id, schedule.id
            )
            return
        raise AccessDeniedError(f"Only the creator of a schedule can {verb} it")

    def _assert_may_run(
        self,
        creator_id: int | None,
        definition: ReportDefinition,
        email: object,
        mattermost: object,
    ) -> None:
        denial = schedule_denial(
            self.db, creator_id, definition.sections, email=email, mattermost=mattermost
        )
        if denial is not None:
            raise ValidationFailedError(f"The schedule cannot run: {denial}")

    def _check_delivery(self, email: dict[str, Any] | None) -> None:
        if not email:
            return
        allowed = MailService(self.db).settings().allowed_recipient_domains
        blocked = disallowed_recipients(email["to"], allowed)
        if blocked:
            raise ValidationFailedError(
                f"Not allowed as recipient: {', '.join(blocked)}. "
                f"Allowed domains: {', '.join(allowed)}"
            )

    @staticmethod
    def _changes(data: ReportScheduleUpdate) -> dict[str, Any]:
        """The fields to write. ``email`` / ``mattermost`` / ``name`` may be cleared with null."""
        dumped = data.model_dump(mode="json", exclude_unset=True)
        nullable = {"name", "email", "mattermost"}
        changes = {k: v for k, v in dumped.items() if v is not None or k in nullable}
        if "run_at" in changes:
            run_at: datetime | None = data.run_at
            changes["run_at"] = run_at
        return changes

    def _register(self, schedule: ReportSchedule, *, name_suffix: str = "") -> None:
        if not schedule.enabled:
            self.db.commit()
            return
        cron_id, scheduled_id = hatchet_triggers.create_trigger(
            hatchet,
            workflow_name=_WORKFLOW_NAME,
            cron_name=f"report-schedule-{schedule.id}{name_suffix}",
            schedule_type=schedule.schedule_type,
            cron_expression=schedule.cron_expression,
            run_at=schedule.run_at,
            trigger_input={"schedule_id": schedule.id},
            metadata={"report_schedule_id": schedule.id},
            label=f"report_schedule_id={schedule.id}",
        )
        self.repo.set_hatchet_ids(schedule, cron_id, scheduled_id)

    def _delete_entry(
        self,
        cron_id: str | None,
        scheduled_id: str | None,
        *,
        schedule_id: int,
        best_effort: bool,
    ) -> None:
        hatchet_triggers.delete_trigger(
            hatchet,
            cron_id,
            scheduled_id,
            best_effort=best_effort,
            label=f"report_schedule_id={schedule_id}",
        )

    def _remove(self, schedule: ReportSchedule) -> None:
        self._delete_entry(
            schedule.hatchet_cron_id,
            schedule.hatchet_scheduled_id,
            schedule_id=schedule.id,
            best_effort=False,
        )
        self.repo.delete(schedule)

    def _dispatch(self, schedule_id: int, run_id: int) -> None:
        from hatchet.workflows.report_schedule_trigger import (
            ReportScheduleTriggerInput,
            workflow,
        )

        # End the read transaction: the call takes ~17 s to fail when the engine is down.
        self.db.commit()
        try:
            if dispatch_breaker.is_open():
                raise ConnectionError("a recent dispatch to Hatchet failed")
            workflow.run(
                ReportScheduleTriggerInput(schedule_id=schedule_id, execution_id=run_id),
                wait_for_result=False,
            )
        except Exception:
            dispatch_breaker.record_failure()
            logger.exception("Report schedule dispatch failed run_id=%s", run_id)
            self.repo.fail_active_runs(_ENGINE_DOWN, run_id=run_id)
            return
        dispatch_breaker.record_success()

    @staticmethod
    def _response(
        schedule: ReportSchedule,
        report_name: str,
        last_status: str | None,
        *,
        can_manage: bool,
        detailed: bool = True,
    ) -> ReportScheduleResponse:
        fields = {
            key: getattr(schedule, key)
            for key in ReportScheduleResponse.model_fields
            if key not in ("report_name", "last_status", "can_manage")
        }
        if fields["email"] and not detailed:
            fields["email"] = {**fields["email"], "to": [], "subject": None, "message": None}
        return ReportScheduleResponse.model_validate(
            {
                **fields,
                "report_name": report_name,
                "last_status": last_status,
                "can_manage": can_manage,
            }
        )

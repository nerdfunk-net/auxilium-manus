"""One execution of a report schedule: generate, check completeness, email, announce.

A report that is incomplete is stored but not delivered, and nobody is notified. A failed email
stops the Mattermost announcement. The reason of every failure ends up on the execution row.

A worker thread cannot be killed, so instead nothing is generated or sent unless ``_Gate`` still
allows it: within the delivery window (far shorter than the task timeout, so a later execution
never overlaps a send), with the execution still open and the creator still permitted.

Generating and mailing are synchronous (and call ``asyncio.run``), so they run in a worker
thread with a database session of their own; only the Mattermost post runs on the event loop.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from sqlalchemy.orm import Session

import service_factory
from models.mail import SendSnapshotRequest
from models.report_definitions import SnapshotContent
from models.report_schedules import EmailDelivery, MattermostDelivery
from repositories.report_definitions_repository import ReportDefinitionsRepository
from repositories.report_schedules_repository import ReportSchedulesRepository
from repositories.user_repository import UserRepository
from services.mail.errors import MailError, MailRecipientNotAllowedError
from services.mattermost.common.exceptions import MattermostAPIError, MattermostValidationError
from services.reports.csv_export import NothingToExportError, snapshot_csv
from services.reports.pdf_renderer import PdfRenderError, PdfTooLargeError
from services.reports.report_mailer import AttachmentTooLargeError, ReportMailer
from services.reports.report_service import ReportService, incomplete_reasons
from services.reports.scheduling.authorization import schedule_denial
from services.settings.source_config_base import SourceNotFoundError

logger = logging.getLogger(__name__)

MAX_RUNS_PER_SCHEDULE = 50
# Nothing starts later than this after the execution began.
DELIVERY_WINDOW_SECONDS = 600
_MAIL_FAILED = "The mail could not be sent. Ask an administrator to check the mail settings."
_INTERNAL = "The report could not be generated or delivered. See the server log."
_POST_FAILED = "Mattermost message not posted. Check the source, team and channel."
_TOO_LATE = "Stopped: the execution took too long"
_CLOSED = "Stopped: the execution was interrupted or its schedule removed"


@dataclass(frozen=True)
class _Gate:
    """Asked before each effect; the answer is read from the database every time."""

    schedule_id: int
    run_id: int
    deadline: float
    cancelled: threading.Event

    def stop_reason(self, db: Session) -> str | None:
        if self.cancelled.is_set() or time.monotonic() > self.deadline:
            return _TOO_LATE
        db.expire_all()
        repository = ReportSchedulesRepository(db)
        run = repository.get_run(self.run_id)
        schedule = repository.get(self.schedule_id)
        if run is None or run.status != "running" or schedule is None:
            return _CLOSED
        definition = ReportDefinitionsRepository(db).get(schedule.definition_id)
        if definition is None:
            return _CLOSED
        denial = schedule_denial(
            db,
            schedule.created_by_id,
            definition.sections,
            email=schedule.email,
            mattermost=schedule.mattermost,
        )
        return None if denial is None else f"Stopped: {denial}"


@dataclass(frozen=True)
class _Progress:
    snapshot_id: int | None = None
    report_name: str = ""
    generated_at: datetime | None = None
    mattermost: MattermostDelivery | None = None
    emailed: bool = False
    posted: bool = False
    error: str | None = None


def _mail_error(exc: Exception) -> str:
    """Messages about the content are shown; transport and login details stay in the log."""
    shown = (
        MailRecipientNotAllowedError,
        AttachmentTooLargeError,
        PdfTooLargeError,
        PdfRenderError,
    )
    return f"Email not sent: {exc}" if isinstance(exc, shown) else _MAIL_FAILED


def _csv_attachments(mailer: ReportMailer, snapshot_id: int) -> list[tuple[str, bytes]]:
    content = SnapshotContent.model_validate(mailer.reports.get_snapshot(snapshot_id).content)
    try:
        export = snapshot_csv(content)
    except NothingToExportError:
        return []
    return [(export.filename, export.data)]


def _email(db: Session, snapshot_id: int, email: EmailDelivery, actor_id: int) -> str | None:
    """Send the snapshot; the reason it failed, or ``None``."""
    mailer = ReportMailer(db)
    request = SendSnapshotRequest(
        to=email.to,
        subject=email.subject,
        message=email.message,
        include_pdf=email.attach_pdf,
    )
    try:
        extra = _csv_attachments(mailer, snapshot_id) if email.attach_csv else []
        mailer.send(snapshot_id, request, actor_id=actor_id, extra_attachments=extra)
    except (MailError, PdfTooLargeError, PdfRenderError) as exc:
        logger.warning("Scheduled report snapshot_id=%s not mailed: %s", snapshot_id, exc)
        return _mail_error(exc)
    return None


def _generate_and_email(session_factory: Callable[[], Session], gate: _Gate) -> _Progress:
    with session_factory() as db:
        reason = gate.stop_reason(db)
        if reason is not None:
            return _Progress(error=reason)
        schedule = ReportSchedulesRepository(db).get(gate.schedule_id)
        if schedule is None or schedule.created_by_id is None:
            return _Progress(error="The schedule no longer exists")
        user = UserRepository(db).get_by_id(schedule.created_by_id)
        if user is None:
            return _Progress(error="The creator of the schedule no longer exists")
        # Plain values first: generating commits and rolls back, which expires ORM objects.
        user_id, username, definition_id = user.id, user.username, schedule.definition_id
        email = EmailDelivery.model_validate(schedule.email) if schedule.email else None
        mattermost = (
            MattermostDelivery.model_validate(schedule.mattermost) if schedule.mattermost else None
        )
        reports = ReportService(db, actor_user_id=user_id)
        report_name = reports.get_definition(definition_id).name
        snapshot = reports.generate(definition_id, actor_name=username)
        progress = _Progress(
            snapshot_id=snapshot.id,
            report_name=report_name,
            generated_at=snapshot.generated_at,
            mattermost=mattermost,
        )
        if snapshot.status != "complete":
            reasons = incomplete_reasons(snapshot.content)
            return replace(progress, error=f"The report is incomplete, not delivered. {reasons}")
        if email is None:
            return progress
        reason = gate.stop_reason(db)
        if reason is not None:
            return replace(progress, error=reason)
        error = _email(db, progress.snapshot_id or 0, email, user_id)
        return replace(progress, emailed=error is None, error=error)


def _announcement(progress: _Progress, template: str) -> str:
    generated = progress.generated_at or datetime.now(UTC)
    return template.replace("{report_name}", progress.report_name).replace(
        "{generated_at}", generated.strftime("%Y-%m-%d %H:%M UTC")
    )


async def _announce(
    session_factory: Callable[[], Session], gate: _Gate, progress: _Progress
) -> _Progress:
    target = progress.mattermost
    if target is None or progress.error is not None:
        return progress
    try:
        with session_factory() as db:
            reason = gate.stop_reason(db)
            if reason is not None:
                return replace(progress, error=reason)
            config = service_factory.build_mattermost_source_config_service(db)
            credentials = config.resolve_credentials(target.mattermost_source_id)
        client = service_factory.get_mattermost_app_service()
        channel = await client.get_channel_by_name(
            credentials, target.team_name, target.channel_name
        )
        await client.create_post(
            credentials, channel["id"], _announcement(progress, target.message)
        )
    except (SourceNotFoundError, MattermostValidationError, MattermostAPIError) as exc:
        logger.warning("Scheduled report announcement failed: %s", exc)
        # The exception text can name hosts and redirect targets: log only.
        return replace(progress, error=_POST_FAILED)
    return replace(progress, posted=True)


async def execute_run(
    session_factory: Callable[[], Session], *, schedule_id: int, run_id: int
) -> str:
    """Run a claimed execution to its end and return its final status."""
    progress = _Progress()
    gate = _Gate(schedule_id, run_id, time.monotonic() + DELIVERY_WINDOW_SECONDS, threading.Event())
    try:
        progress = await asyncio.to_thread(_generate_and_email, session_factory, gate)
        progress = await _announce(session_factory, gate, progress)
    except asyncio.CancelledError:
        gate.cancelled.set()  # the thread lives on; it must not send anything any more
        raise
    except Exception:
        # A constant: the exception text can carry server details.
        logger.exception("Report schedule execution failed run_id=%s", run_id)
        progress = replace(progress, error=_INTERNAL)
    status = "success" if progress.error is None else "failed"
    with session_factory() as db:
        repository = ReportSchedulesRepository(db)
        repository.finish_run(
            run_id,
            status=status,
            snapshot_id=progress.snapshot_id,
            emailed=progress.emailed,
            posted=progress.posted,
            error=progress.error,
        )
        repository.prune_runs(schedule_id, MAX_RUNS_PER_SCHEDULE)
    return status

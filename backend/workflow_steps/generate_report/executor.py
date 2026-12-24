"""Executor for the generate-report step.

Generates a snapshot of one saved report as the user the run acts for and hands its PDF and/or
CSV and its text to later steps (``common/run_files.py``; send-mail attaches them). It runs once
per step execution and needs no devices. A partial snapshot (a section failed) takes the
``failure`` path, with its files.

The report services are synchronous and the Nautobot source calls ``asyncio.run``, so the work
happens in a worker thread with a database session of its own.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session

from core.database import get_db_session
from core.models.runs import WorkflowRun
from models.failure import FailureInfo
from models.report_definitions import SnapshotContent
from models.workflow_context import StepOutcome, WorkflowContext
from services.auth.rbac_service import RBACService
from services.reports.csv_export import NothingToExportError, snapshot_csv
from services.reports.pdf_renderer import PdfRenderError, PdfTooLargeError
from services.reports.report_mailer import ReportMailer, pdf_filename
from services.reports.report_service import ReportNotFoundError, ReportService
from services.reports.sources.registry import SOURCE_PERMISSIONS
from services.users.user_service import UserService
from services.workflow_context.flags import parse_bool_flag
from workflow_steps.common.failure_records import INVALID_INPUT
from workflow_steps.common.run_files import RunFile, RunFileRole, with_run_files
from workflow_steps.generate_report.config import get_config

if TYPE_CHECKING:
    from services.artifacts import ArtifactService
    from services.network.netmiko.session_pool import DeviceSessionPool

logger = logging.getLogger(__name__)

_STEP_ID = "generate-report"
_PERMISSION_DENIED = FailureInfo(phase="config", kind="permission_denied", hint="check_permissions")


@dataclass(frozen=True)
class _Settings:
    report_id: int
    create_pdf: bool
    create_csv: bool


@dataclass(frozen=True)
class _File:
    name: str
    role: RunFileRole
    media_type: str
    data: bytes


@dataclass(frozen=True)
class _Result:
    name: str
    summary: str
    failure: FailureInfo | None = None
    files: tuple[_File, ...] = ()


def _report_id(config: dict[str, Any]) -> int:
    links = config.get("linked_reports")
    entry = links[0] if isinstance(links, list) and len(links) == 1 else None
    report_id = entry.get("report_id") if isinstance(entry, dict) else None
    if not isinstance(report_id, int) or isinstance(report_id, bool) or report_id <= 0:
        raise ValueError(f"{_STEP_ID}: choose the report to generate")
    return report_id


def _parse(config: dict[str, Any]) -> _Settings:
    defaults = get_config()

    def flag(key: str) -> bool:
        return parse_bool_flag(config, key, default=defaults[key], step_id=_STEP_ID)

    return _Settings(
        report_id=_report_id(config),
        create_pdf=flag("create_pdf"),
        create_csv=flag("create_csv"),
    )


def _username(db: Session, user_id: int) -> str:
    user = UserService(db).get_user(user_id)
    if user is None:
        raise ValueError(f"{_STEP_ID}: the user this run acts for no longer exists")
    return user.username


def _missing_permission(db: Session, user_id: int, needed: set[tuple[str, str]]) -> str | None:
    """The first of ``needed`` the user does not hold, as ``resource:action``."""
    rbac = RBACService(db)
    for resource, action in sorted(needed):
        if not rbac.has_permission(user_id, resource, action):
            return f"{resource}:{action}"
    return None


def _source_permissions(sections: list[dict[str, Any]]) -> set[tuple[str, str]]:
    sources = {(section.get("query") or {}).get("source") for section in sections}
    return {SOURCE_PERMISSIONS[source] for source in sources if source in SOURCE_PERMISSIONS}


def _incomplete_reasons(content: dict[str, Any]) -> str:
    parsed = SnapshotContent.model_validate(content)
    failed = [f"{s.section.title}: {s.error}" for s in parsed.sections if s.status != "ok"]
    if parsed.body is not None and parsed.body.error:
        failed.append(f"report text: {parsed.body.error}")
    return "; ".join(failed)


def _generate(settings: _Settings, user_id: int) -> _Result:
    db = get_db_session()
    try:
        reports = ReportService(db, actor_user_id=user_id)
        try:
            definition = reports.get_definition(settings.report_id)
        except ReportNotFoundError as exc:
            raise ValueError(f"{_STEP_ID}: the selected report no longer exists") from exc
        missing = _missing_permission(db, user_id, _source_permissions(definition.sections))
        if missing is not None:
            return _Result(
                "failure",
                f"The report reads a source the user of this run may not read ({missing})",
                _PERMISSION_DENIED,
            )
        snapshot = reports.generate(settings.report_id, actor_name=_username(db, user_id))
        snapshot_id, name, status = snapshot.id, snapshot.name, snapshot.status
        reasons = _incomplete_reasons(snapshot.content) if status != "complete" else ""
        try:
            files = _files(db, snapshot_id, settings)
        except (PdfTooLargeError, PdfRenderError) as exc:
            return _Result("failure", f"'{name}': no PDF could be made: {exc}", INVALID_INPUT)
        if status != "complete":
            summary = f"'{name}' is incomplete. {reasons}"
            return _Result("failure", summary, INVALID_INPUT, files)
        return _Result("success", f"generated '{name}'", files=files)
    finally:
        db.close()


def _files(db: Session, snapshot_id: int, settings: _Settings) -> tuple[_File, ...]:
    mailer = ReportMailer(db)
    files: list[_File] = []
    if settings.create_pdf:
        filename, data = mailer.pdf(snapshot_id)
        files.append(_File(filename, "attachment", "application/pdf", data))
    if settings.create_csv:
        content = SnapshotContent.model_validate(mailer.reports.get_snapshot(snapshot_id).content)
        try:
            export = snapshot_csv(content)
        except NothingToExportError:
            logger.info("%s: snapshot %s has no data for a CSV", _STEP_ID, snapshot_id)
        else:
            files.append(_File(export.filename, "attachment", export.media_type, export.data))
    name, markdown = mailer.markdown(snapshot_id)
    text_name = pdf_filename(name).removesuffix(".pdf") + ".md"
    files.append(_File(text_name, "body", "text/markdown", markdown.encode("utf-8")))
    return tuple(files)


async def execute(
    *,
    config: dict[str, Any],
    context: WorkflowContext,
    run: WorkflowRun,
    artifact_service: ArtifactService,
    node_id: str,
    device_sessions: DeviceSessionPool,
) -> list[StepOutcome]:
    del device_sessions

    settings = _parse(config)
    if run.triggered_by_id is None:
        raise ValueError(f"{_STEP_ID}: this run acts for no user")
    logger.info("%s started run_id=%s node_id=%s", _STEP_ID, context.run_id, node_id)
    result = await asyncio.to_thread(_generate, settings, run.triggered_by_id)
    stored = [
        RunFile(
            name=item.name,
            role=item.role,
            ref=await artifact_service.store_file(
                content=item.data,
                kind="report",
                run_id=context.run_id,
                media_type=item.media_type,
            ),
        )
        for item in result.files
    ]
    logger.info(
        "%s finished run_id=%s node_id=%s outcome=%s files=%d",
        _STEP_ID,
        context.run_id,
        node_id,
        result.name,
        len(stored),
    )
    return [
        StepOutcome(
            name=result.name,
            context=with_run_files(context, node_id, stored),
            summary=result.summary,
            failure=result.failure,
        )
    ]

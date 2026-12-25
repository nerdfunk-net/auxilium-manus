"""Scheduled workflows and reports for Ask the Net (doc/AI_TOOL_CHAIN.md §65). Pure reads."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from services.ai_assistant.schedule_reader import ScheduleAccessError, ScheduleReader
from services.ai_assistant.tools.base import Tool, ToolContext, ToolOutput
from services.ai_assistant.tools.output import json_output, no_access

# ``ToolContext.extras`` slots holding the two readers.
WORKFLOW_SCHEDULES_KEY = "workflow_schedules"
REPORT_SCHEDULES_KEY = "report_schedules"
MAX_LISTED = 50

_NO_WORKFLOW_ACCESS = no_access("You cannot see workflow schedules (missing permission).")
_NO_REPORT_ACCESS = no_access("You cannot see report schedules (missing permission).")
_NEVER = datetime.max.replace(tzinfo=UTC)


class ListSchedulesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled_only: bool = Field(False, description="True to leave out switched-off schedules.")
    name_contains: str | None = Field(
        None,
        min_length=1,
        max_length=200,
        description="Part of the workflow, report or schedule name, in any case.",
    )


class ListWorkflowSchedulesInput(ListSchedulesInput):
    workflow_id: int | None = Field(None, ge=1, description="Only this workflow's schedules.")


def _order(row: dict[str, Any]) -> tuple[bool, datetime]:
    """Enabled first, then the one that fires soonest."""
    when = row.get("next_run_at")
    if when is not None and when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return (not row["enabled"], when or _NEVER)


def _named(row: dict[str, Any], needle: str) -> bool:
    return any(
        needle in str(row.get(key) or "").casefold() for key in ("name", "workflow", "report")
    )


def _selected(rows: list[dict[str, Any]], args: ListSchedulesInput) -> list[dict[str, Any]]:
    """The rows the filters ask for; applied before the cap, so a named one is always found."""
    if args.enabled_only:
        rows = [row for row in rows if row["enabled"]]
    if args.name_contains:
        needle = args.name_contains.casefold()
        rows = [row for row in rows if _named(row, needle)]
    if isinstance(args, ListWorkflowSchedulesInput) and args.workflow_id is not None:
        rows = [row for row in rows if row.get("workflow_id") == args.workflow_id]
    return rows


async def _listing(
    ctx: ToolContext, key: str, args: ListSchedulesInput, denied: ToolOutput
) -> ToolOutput:
    reader: ScheduleReader = ctx.extras[key]
    try:
        rows = await reader.list_schedules()
    except ScheduleAccessError:
        return denied
    rows = sorted(_selected(rows, args), key=_order)
    result: dict[str, Any] = {
        "total": len(rows),
        "enabled": sum(1 for row in rows if row["enabled"]),
        "time_zone": "UTC",
        "schedules": rows[:MAX_LISTED],
    }
    if len(rows) > MAX_LISTED:
        result["note"] = (
            f"Showing {MAX_LISTED} of {len(rows)}. A schedule that is not shown still exists: "
            "search for it with name_contains."
        )
    return json_output(ctx, result, truncated=len(rows) > MAX_LISTED)


async def _list_workflow_schedules(
    ctx: ToolContext, args: ListWorkflowSchedulesInput
) -> ToolOutput:
    return await _listing(ctx, WORKFLOW_SCHEDULES_KEY, args, _NO_WORKFLOW_ACCESS)


async def _list_report_schedules(ctx: ToolContext, args: ListSchedulesInput) -> ToolOutput:
    return await _listing(ctx, REPORT_SCHEDULES_KEY, args, _NO_REPORT_ACCESS)


def build_workflow_schedule_tools() -> tuple[Tool, ...]:
    return (
        Tool(
            "list_workflow_schedules",
            "The scheduled workflows the user may see: workflow, schedule name, cron expression "
            "or one-time date (UTC), whether it is enabled, and when it last fired and fires "
            "next. It reads only; it cannot create or change a schedule.",
            ListWorkflowSchedulesInput,
            _list_workflow_schedules,
        ),
    )


def build_report_schedule_tools() -> tuple[Tool, ...]:
    return (
        Tool(
            "list_report_schedules",
            "The scheduled reports: report, schedule name, cron expression or one-time date "
            "(UTC), whether it is enabled, when it last fired and fires next, the result of the "
            "last execution and the delivery channels (not the recipients). It reads only; it "
            "cannot create or change a schedule.",
            ListSchedulesInput,
            _list_report_schedules,
        ),
    )

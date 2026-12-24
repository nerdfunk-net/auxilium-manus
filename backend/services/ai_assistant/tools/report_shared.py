"""What the reports-page tools (``report_tools``) and the Ask the Net report tools
(``report_general_tools``) share (AT9a-05): the catalogue view, rows keyed by column and the
answer to a query.

The reader contracts and their errors live in ``report_reader``, so the read of a query and the
mapping of its errors are here too; each surface passes its own no-access answer.
"""

from __future__ import annotations

from typing import Any

from models.reports import DatasetInfo, QueryResult, ReportQuery
from services.ai_assistant.controller_reader import BudgetExceededError
from services.ai_assistant.report_reader import GeneralReportReader, ReportAccessError, ReportReader
from services.ai_assistant.tools.base import ToolContext, ToolOutput
from services.ai_assistant.tools.output import json_output
from services.reports.errors import ReportQueryError

# What the model is told when its report-query budget is spent (D4-c; same shape as the other
# per-user read budgets). The budget itself is ``report_reader.BUDGET_*``.
BUDGET_REFUSAL = (
    "Too many report queries in a short time (each query counts against the budget); "
    "ask the user to try again in a minute."
)

#: How to use a field that only works in ``filters``.
_FILTER_USAGE = {
    "contact_team": "filters only, op 'eq', value 'contact:<name>' or 'team:<name>'",
}

#: Query rows shown to the model; the counts and the note cover the rest.
MAX_ROWS_SHOWN = 100


def dataset_view(dataset: DatasetInfo) -> dict[str, Any]:
    """Names and types only: sample values and null shares describe the data, so they stay out."""
    view: dict[str, Any] = {
        "name": dataset.name,
        "mode": dataset.mode,
        "fields": [{"name": f.name, "type": f.type} for f in dataset.fields],
        "last_collected_at": dataset.last_collected_at,
    }
    if dataset.filter_fields:
        view["filter_only_fields"] = [
            {"name": f.name, "usage": _FILTER_USAGE.get(f.name, "filters only")}
            for f in dataset.filter_fields
        ]
    return view


def rows_as_dicts(columns: list[dict[str, Any]], rows: list[list[Any]]) -> list[dict[str, Any]]:
    """Rows keyed by column so the structured redactor can mask secret-named columns."""
    keys = [c["key"] for c in columns]
    return [dict(zip(keys, row, strict=False)) for row in rows]


async def query_rows_output(
    ctx: ToolContext,
    reader: ReportReader | GeneralReportReader,
    query: ReportQuery,
    *,
    no_access: ToolOutput,
    reports_page: bool,
) -> ToolOutput:
    """Runs the query as the reader's user and answers it; every reader error has its answer.

    ``no_access`` is the surface's own sentence for a user without the permission. A spent
    ``reports-query`` budget answers ``BUDGET_REFUSAL``; an invalid query says why.
    """
    try:
        result = await reader.run_query(query)
    except ReportAccessError:
        return no_access
    except BudgetExceededError:
        return ToolOutput(BUDGET_REFUSAL, is_error=True)
    except ReportQueryError as exc:
        return ToolOutput(f"The query is invalid: {exc}", is_error=True)
    return rows_output(ctx, result, reports_page=reports_page)


def rows_output(ctx: ToolContext, result: QueryResult, *, reports_page: bool) -> ToolOutput:
    """The answer to a report query: the first ``MAX_ROWS_SHOWN`` rows, the count and a note.

    When the query limit cut the result, the count is only a lower bound. The two surfaces word
    that case differently (pinned by tests; unifying them changes model-facing text): the reports
    page (``reports_page``) also returns ``rows_returned`` and says "showing N" only when rows were
    left out; Ask the Net always says "showing N".
    """
    columns = [c.model_dump() for c in result.columns]
    shown = result.rows[:MAX_ROWS_SHOWN]
    cut = len(shown) < len(result.rows)
    # The count and the note come before the rows: a size cut of the answer drops the tail first.
    payload: dict[str, Any] = {"columns": [c["key"] for c in columns]}
    if result.truncated:
        if reports_page:
            payload["rows_returned"] = len(result.rows)
        showing = f"; showing {len(shown)}" if cut or not reports_page else ""
        payload["note"] = (
            f"At least {len(result.rows)} rows matched (the query limit was reached){showing}. "
            "Use group_by + metrics for exact totals, or add filters."
        )
    else:
        payload["total_rows"] = len(result.rows)
        if cut:
            payload["note"] = (
                f"Showing {len(shown)} of {len(result.rows)} rows. Summarize (group_by + "
                "metrics) for exact totals instead of counting rows."
            )
    payload["rows"] = rows_as_dicts(columns, shown)
    return json_output(ctx, payload, truncated=cut or result.truncated)

"""What the reports-page tools (``report_tools``) and the Ask the Net report tools
(``report_general_tools``) share (AT9a-05): the catalogue view, rows keyed by column and the
answer to a query.

The access error classes still live in ``report_tools`` (their move to the reader is WP-12), so the
part of a query handler that calls the reader stays in each module; everything after the read is
here.
"""

from __future__ import annotations

import json
from typing import Any

from models.reports import DatasetInfo, QueryResult
from services.ai_assistant.tools.base import ToolContext, ToolOutput
from services.ai_assistant.tools.output import json_output

#: Query rows shown to the model; the counts and the note cover the rest.
MAX_ROWS_SHOWN = 100


def json_text(value: Any) -> str:
    """JSON of a value that needs no redaction or cap (catalogue, names, markers)."""
    return json.dumps(value, default=str, indent=1)


def dataset_view(dataset: DatasetInfo) -> dict[str, Any]:
    """Names and types only: sample values and null shares describe the data, so they stay out."""
    return {
        "name": dataset.name,
        "mode": dataset.mode,
        "fields": [{"name": f.name, "type": f.type} for f in dataset.fields],
        "last_collected_at": dataset.last_collected_at,
    }


def rows_as_dicts(columns: list[dict[str, Any]], rows: list[list[Any]]) -> list[dict[str, Any]]:
    """Rows keyed by column so the structured redactor can mask secret-named columns."""
    keys = [c["key"] for c in columns]
    return [dict(zip(keys, row, strict=False)) for row in rows]


def query_rows_output(ctx: ToolContext, result: QueryResult, *, reports_page: bool) -> ToolOutput:
    """The answer to a report query: the first ``MAX_ROWS_SHOWN`` rows, the count and a note.

    When the query limit cut the result, the count is only a lower bound. The two surfaces word
    that case differently (pinned by tests; unifying them changes model-facing text): the reports
    page (``reports_page``) also returns ``rows_returned`` and says "showing N" only when rows were
    left out; Ask the Net always says "showing N".
    """
    columns = [c.model_dump() for c in result.columns]
    shown = result.rows[:MAX_ROWS_SHOWN]
    cut = len(shown) < len(result.rows)
    payload: dict[str, Any] = {
        "columns": [c["key"] for c in columns],
        "rows": rows_as_dicts(columns, shown),
    }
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
    return json_output(ctx, payload, truncated=cut or result.truncated)

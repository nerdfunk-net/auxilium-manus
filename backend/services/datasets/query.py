"""Check a declarative query against a dataset and the user's rights, then run it over rows.

Every field a query names (column, filter, group, metric, order) is checked: a filter or a count
reveals a value as much as a column does. One refused field refuses the whole query. An empty
``select`` names nothing, so it returns what the user may read and says what was left out.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

from models.reports import DEVICE_NAME_FIELD, QueryResult, ReportQuery
from services.datasets.definition import DatasetDef, FieldDef
from services.reports.errors import ReportQueryError
from services.reports.sources import row_evaluator


class DatasetError(Exception):
    """A query that cannot be answered; the text is safe to show to the user and the model."""


class FieldRefusedError(DatasetError):
    """The user lacks a permission or a data switch the query needs."""


@dataclass(frozen=True)
class ResolvedQuery:
    query: ReportQuery
    # Every field the query reads, so the loader fetches only what is needed.
    fields: frozenset[str]
    permissions: frozenset[str]
    sharing: frozenset[str]
    # Field name -> what the user would need; only filled for an empty ``select``.
    omitted: dict[str, str]


def resolve(
    dataset: DatasetDef,
    query: ReportQuery,
    *,
    holds: Collection[str],
    shares: Collection[str],
) -> ResolvedQuery:
    """The query with its field list decided, or a ``DatasetError``. Reads no data."""
    _need(dataset.base_permissions, holds, dataset.base_sharing, shares, dataset.name)
    omitted: dict[str, str] = {}
    if not query.select and not query.metrics:
        readable = []
        for entry in dataset.fields:
            missing = _missing(entry, holds, shares)
            if missing:
                omitted[entry.name] = missing
            else:
                readable.append(entry.name)
        if not readable:  # an empty list would mean "every field" to the evaluator
            raise FieldRefusedError(f"You may not read any field of '{dataset.name}'.")
        query = query.model_copy(update={"select": readable})

    used = _used_fields(dataset, query)
    for entry in used:
        missing = _missing(entry, holds, shares)
        if missing:
            raise FieldRefusedError(f"The field '{entry.name}' needs {missing}.")
    try:
        row_evaluator.validate(query, dataset.info())
    except ReportQueryError as exc:
        raise DatasetError(str(exc)) from exc
    return ResolvedQuery(
        query=query,
        fields=frozenset(entry.name for entry in used),
        permissions=dataset.base_permissions
        | {entry.permission for entry in used if entry.permission},
        sharing=frozenset(dataset.base_sharing) | {entry.sharing for entry in used},
        omitted=omitted,
    )


def run(
    dataset: DatasetDef, resolved: ResolvedQuery, rows: Sequence[dict[str, Any]]
) -> QueryResult:
    try:
        return row_evaluator.evaluate(resolved.query, dataset.info(), rows)
    except ReportQueryError as exc:
        raise DatasetError(str(exc)) from exc


def _missing(entry: FieldDef, holds: Collection[str], shares: Collection[str]) -> str | None:
    if entry.permission and entry.permission not in holds:
        return f"the permission {entry.permission}"
    if entry.sharing not in shares:
        return f"the {entry.sharing} data switch"
    return None


def _need(
    permissions: frozenset[str],
    holds: Collection[str],
    sharing: Collection[str],
    shares: Collection[str],
    name: str,
) -> None:
    for permission in sorted(permissions):
        if permission not in holds:
            raise FieldRefusedError(f"The dataset '{name}' needs the permission {permission}.")
    for switch in sorted(sharing):
        if switch not in shares:
            raise FieldRefusedError(f"The dataset '{name}' needs the {switch} data switch.")


def _used_fields(dataset: DatasetDef, query: ReportQuery) -> list[FieldDef]:
    metric_keys = {m.alias or (f"{m.op}_{m.field}" if m.field else m.op) for m in query.metrics}
    names = [
        *query.select,
        *query.group_by,
        *(f.field for f in query.filters),
        *(m.field for m in query.metrics if m.field),
        *(o.key for o in query.order_by if o.key not in metric_keys),
    ]
    if any(m.op == "count_devices" for m in query.metrics):
        names.append(DEVICE_NAME_FIELD)
    used: dict[str, FieldDef] = {}
    for name in names:
        entry = dataset.field(name)
        if entry is None:
            raise DatasetError(f"unknown field {name!r} in dataset {dataset.name!r}")
        used[name] = entry
    return list(used.values())

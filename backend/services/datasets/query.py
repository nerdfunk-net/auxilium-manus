"""Check a declarative query against a dataset and the user's rights, then run it over rows.

Every field a query names (column, filter, group, metric, order) is checked: a filter or a count
reveals a value as much as a column does. One refused field refuses the whole query. An empty
``select`` names nothing, so it returns what the user may read and says what was left out.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from nautobot_read.vocabularies import PATH_SEPARATOR, fold_path

from models.reports import DEVICE_NAME_FIELD, Filter, QueryResult, ReportQuery
from services.datasets.definition import ITEMS_SUFFIX, DatasetDef, FieldDef
from services.reports.errors import ReportQueryError
from services.reports.sources import row_evaluator

_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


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
    today: date | None = None,
) -> ResolvedQuery:
    """The query with its field list and dates decided, or a ``DatasetError``. Reads no data."""
    check_base(dataset, holds=holds, shares=shares)
    query = _with_dates(dataset, query, today or datetime.now(UTC).date())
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


def row_filter(dataset: DatasetDef, resolved: ResolvedQuery) -> Callable[[dict[str, Any]], bool]:
    """Whether a row passes the query's filters. A loader whose rows multiply uses it to keep
    only matching ones; ``run`` applies the same test."""
    in_tree, in_list, in_net, others = [], [], [], []
    for condition in resolved.query.filters:
        entry = dataset.field(condition.field)
        if entry is not None and entry.multi and condition.op == "contains":
            raise DatasetError(
                f"{condition.field} holds several entries; filter with eq or in, which match "
                "one whole entry."
            )
        matches_entry = condition.op in ("eq", "ne", "in")
        if entry is not None and matches_entry and entry.hierarchy:
            in_tree.append(condition)
        elif entry is not None and matches_entry and entry.network:
            in_net.append(condition)
        elif entry is not None and matches_entry and (entry.multi or entry.aliases):
            in_list.append(condition)
        else:
            others.append(condition)
    try:
        flat = row_evaluator.matcher(others, dataset.info())
    except ReportQueryError as exc:
        raise DatasetError(str(exc)) from exc
    return lambda row: (
        all(in_location(row.get(c.field), c) for c in in_tree)
        and all(has_entry(row.get(c.field + ITEMS_SUFFIX), c) for c in in_list)
        and all(in_network(row.get(c.field + ITEMS_SUFFIX), c) for c in in_net)
        and flat(row)
    )


def has_entry(items: Sequence[str] | None, condition: Filter) -> bool:
    """Whether one of ``items`` is one of the named entries (``ne``: none is); case is ignored."""
    values = condition.value if condition.op == "in" else [condition.value]
    wanted = {str(value).casefold() for value in values}
    hit = any(item.casefold() in wanted for item in items or ())
    return hit != (condition.op == "ne")


def run(
    dataset: DatasetDef, resolved: ResolvedQuery, rows: Sequence[dict[str, Any]]
) -> QueryResult:
    keep = row_filter(dataset, resolved)
    query = resolved.query.model_copy(update={"filters": []})
    try:
        return row_evaluator.evaluate(query, dataset.info(), [r for r in rows if keep(r)])
    except ReportQueryError as exc:
        raise DatasetError(str(exc)) from exc


def in_network(addresses: Sequence[str] | None, condition: Filter) -> bool:
    """Whether one of ``addresses`` lies inside one of the named networks (``ne``: none does),
    as Nautobot's ``prefix`` filter on IP addresses counts it."""
    values = condition.value if condition.op == "in" else [condition.value]
    networks = [ipaddress.ip_network(str(value), strict=False) for value in values]
    hit = any(ipaddress.ip_address(a) in net for a in addresses or () for net in networks)
    return hit != (condition.op == "ne")


def in_location(path: str | None, condition: Filter) -> bool:
    """Whether ``path`` is one of the named locations or lies below one (``ne``: it does not).

    A name matches any level of the path, a ``A → B`` value matches that path and below; case is
    ignored.
    """
    values = condition.value if condition.op == "in" else [condition.value]
    place = (path or "").casefold()
    levels = place.split(PATH_SEPARATOR)
    hit = any(
        wanted in levels or place == wanted or place.startswith(wanted + PATH_SEPARATOR)
        for wanted in (fold_path(str(value)) for value in values)
    )
    return hit != (condition.op == "ne")


def _missing(entry: FieldDef, holds: Collection[str], shares: Collection[str]) -> str | None:
    if entry.permission and entry.permission not in holds:
        return f"the permission {entry.permission}"
    if entry.sharing not in shares:
        return f"the {entry.sharing} data switch"
    return None


def check_base(dataset: DatasetDef, *, holds: Collection[str], shares: Collection[str]) -> None:
    """The dataset's base permissions and switches, checked before anything of it is read."""
    for permission in sorted(dataset.base_permissions):
        if permission not in holds:
            raise FieldRefusedError(
                f"The dataset '{dataset.name}' needs the permission {permission}."
            )
    for switch in sorted(dataset.base_sharing):
        if switch not in shares:
            raise FieldRefusedError(f"The dataset '{dataset.name}' needs the {switch} data switch.")


def check_named(
    dataset: DatasetDef, query: ReportQuery, *, holds: Collection[str], shares: Collection[str]
) -> None:
    """Refuses the fields a query names that ``dataset`` already knows and the user may not read;
    for a dataset whose further fields must be fetched first. Reads no data."""
    for name in _named(query):
        entry = dataset.field(name)
        if entry and (missing := _missing(entry, holds, shares)):
            raise FieldRefusedError(f"The field '{entry.name}' needs {missing}.")


def _named(query: ReportQuery) -> list[str]:
    """Every field name a query mentions; an order key that is a metric's is not a field."""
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
    return names


def _with_dates(dataset: DatasetDef, query: ReportQuery, today: date) -> ReportQuery:
    """Filters on date fields with "today" replaced by the server's date and every other value
    checked to be an ISO day, so the model never supplies the current date."""

    def day(value: object) -> str:
        if value == "today":
            return today.isoformat()
        refused = DatasetError(f"{value!r} is no date; use YYYY-MM-DD or 'today'")
        if not _ISO_DAY.fullmatch(str(value)):  # fromisoformat also takes week and compact forms
            raise refused
        try:
            return date.fromisoformat(str(value)).isoformat()
        except ValueError:
            raise refused from None

    filters = []
    for condition in query.filters:
        entry = dataset.field(condition.field)
        if entry and entry.type == "date" and condition.op not in ("is_null", "not_null"):
            value = condition.value
            value = [day(v) for v in value] if condition.op == "in" else day(value)
            condition = condition.model_copy(update={"value": value})
        filters.append(condition)
    return query.model_copy(update={"filters": filters})


def _used_fields(dataset: DatasetDef, query: ReportQuery) -> list[FieldDef]:
    names = _named(query)
    used: dict[str, FieldDef] = {}
    for name in names:
        entry = dataset.field(name)
        if entry is None:
            raise DatasetError(f"unknown field {name!r} in dataset {dataset.name!r}")
        used[name] = entry
    return list(used.values())

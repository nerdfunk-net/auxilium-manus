"""``list_query_datasets`` / ``describe_query_dataset`` / ``query_dataset`` (GENERIC_QUERY.md §66).

Pure reads. The model picks a dataset and writes a declarative query; field names, permissions
and switches are checked before any row is loaded.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from models.reports import Filter, Metric, OrderBy, ReportQuery
from services.ai_assistant.data_sharing import DataClass
from services.ai_assistant.dataset_loading.device_data import (
    DeviceDataRequest,
    detector,
    key_catalogue,
)
from services.ai_assistant.dataset_reader import DatasetReader
from services.ai_assistant.tools.base import Tool, ToolContext, ToolOutput
from services.ai_assistant.tools.dataset_terms import term_device_ids
from services.ai_assistant.tools.output import json_output
from services.ai_assistant.tools.result_publish import publish_table
from services.datasets.config_backups import CONFIG_BACKUPS
from services.datasets.definition import DatasetDef, FieldDef
from services.datasets.device_custom_fields import (
    LOCATION_PREFIX,
    SOURCE_SUFFIX,
    is_custom,
    variants,
)
from services.datasets.device_data import DEVICE_DATA, is_secret_storage_key
from services.datasets.devices import DEVICES
from services.datasets.ipam import IP_ADDRESSES, IPAM_DATASETS, PREFIXES, prepare
from services.datasets.query import (
    DatasetError,
    ResolvedQuery,
    check_base,
    check_named,
    resolve,
    row_filter,
    run,
)
from services.datasets.runs import RUNS, run_scope

DATASET_READER_KEY = "dataset_reader"
DATASETS: tuple[DatasetDef, ...] = (
    CONFIG_BACKUPS,
    DEVICES,
    RUNS,
    PREFIXES,
    IP_ADDRESSES,
    DEVICE_DATA,
)
MAX_STORAGE_KEYS = 10
# Datasets with cf_ fields, which are built from Nautobot's definitions.
_CUSTOM_DATASETS = frozenset({DEVICES.name, *IPAM_DATASETS})
_BY_NAME = {d.name: d for d in DATASETS}
_DATA_CLASSES = {
    "inventory": DataClass.INVENTORY,
    "addresses": DataClass.ADDRESSES,
    "custom_fields": DataClass.CUSTOM_FIELDS,
    "content": DataClass.CONTENT,
}
DatasetName = Literal[
    "config_backups", "devices", "runs", "prefixes", "ip_addresses", "device_data"
]


class ListQueryDatasetsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DescribeQueryDatasetInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset: DatasetName


class QueryDatasetInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset: DatasetName
    select: list[str] = Field(
        default_factory=list,
        max_length=50,
        description="Columns to return; empty = every field you may read. Not with metrics.",
    )
    filters: list[Filter] = Field(
        default_factory=list,
        max_length=20,
        description=(
            "All must match (AND). For OR on one field use op 'in'. A date field takes "
            "YYYY-MM-DD or 'today'."
        ),
    )
    group_by: list[str] = Field(default_factory=list, max_length=3)
    metrics: list[Metric] = Field(
        default_factory=list,
        max_length=10,
        description="Summaries: count, count_devices (distinct devices), min, max, ...",
    )
    order_by: list[OrderBy] = Field(default_factory=list, max_length=5)
    limit: int = Field(default=200, ge=1, le=5000)
    term: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        description=(
            "A local word for a group of devices from the glossary (get_glossary). The server "
            "restricts the rows to those devices; do not translate the word into filters."
        ),
    )


def _reader(ctx: ToolContext) -> DatasetReader:
    return ctx.extras[DATASET_READER_KEY]


def _shared(ctx: ToolContext) -> frozenset[str]:
    return frozenset(k for k, c in _DATA_CLASSES.items() if ctx.sharing.allows(c))


async def _held(ctx: ToolContext) -> frozenset[str]:
    required = {p for d in DATASETS for p in d.base_permissions}
    required |= {f.permission for d in DATASETS for f in d.fields if f.permission}
    return await _reader(ctx).held_permissions(required)


async def _list_query_datasets(ctx: ToolContext, _args: ListQueryDatasetsInput) -> ToolOutput:
    holds = await _held(ctx)
    rows = [
        {"dataset": d.name, "label": d.label, "description": d.description}
        for d in DATASETS
        if d.base_permissions <= holds
    ]
    return json_output(ctx, {"datasets": rows})


def _may_read_custom(ctx: ToolContext) -> bool:
    return ctx.sharing.allows(DataClass.CUSTOM_FIELDS)


def _wants_custom(query: ReportQuery) -> bool:
    """Whether a query can touch ``cf_`` fields: it names one, or asks for every field."""
    if not query.select and not query.metrics:
        return True
    names = [
        *query.select,
        *query.group_by,
        *(f.field for f in query.filters),
        *(m.field or "" for m in query.metrics),
    ]
    return any(is_custom(name) for name in names)


async def _definition(ctx: ToolContext, name: str, *, custom: bool) -> DatasetDef:
    """The dataset; its custom fields are read only when ``custom`` and the user shares them."""
    if name not in _CUSTOM_DATASETS or not custom or not _may_read_custom(ctx):
        return _BY_NAME[name]
    dataset = await _reader(ctx).definition(name)
    if source_id := _reader(ctx).source_id:
        ctx.audit_refs.add(f"nautobot:{source_id}")
    return dataset


async def _describe_query_dataset(ctx: ToolContext, args: DescribeQueryDatasetInput) -> ToolOutput:
    holds = await _held(ctx)
    try:
        check_base(_BY_NAME[args.dataset], holds=holds, shares=_shared(ctx))
        await _reader(ctx).charge()
        dataset = await _definition(ctx, args.dataset, custom=True)
    except DatasetError as exc:
        return ToolOutput(str(exc), is_error=True)
    result = {
        "dataset": dataset.name,
        "description": dataset.description,
        "fields": [_field_row(f, holds, _shared(ctx)) for f in dataset.fields],
    }
    if args.dataset in _CUSTOM_DATASETS and not _may_read_custom(ctx):
        result["note"] = (
            "Its custom field entries are not listed: they need the custom field switch."
        )
    if args.dataset == DEVICE_DATA.name:
        result |= await _stored_names(ctx)
    elif args.dataset == DEVICES.name and _may_read(ctx, DEVICE_DATA, holds):
        # A value the user names may be a stored one, not a Nautobot field.
        result["stored_values"] = {"dataset": DEVICE_DATA.name} | await _stored_names(ctx)
    return json_output(ctx, result)


def _may_read(ctx: ToolContext, dataset: DatasetDef, holds: frozenset[str]) -> bool:
    return dataset.base_permissions <= holds and dataset.base_sharing <= _shared(ctx)


async def _stored_names(ctx: ToolContext) -> dict[str, object]:
    names, more = key_catalogue(await _reader(ctx).storage_keys(), _detector(ctx))
    result: dict[str, object] = {"storage_names": names}
    if more:
        result["storage_names_note"] = f"{more} more storage names are not listed."
    return result


def _detector(ctx: ToolContext) -> Callable[[str], bool]:
    return detector(ctx.redactor, ctx.sharing.allows(DataClass.ADDRESSES))


def _storage_keys(filters: list[Filter], withheld: Callable[[str], bool]) -> tuple[str, ...]:
    """The keys an eq / in filter names; ``DatasetError`` without one, or for one the catalogue
    would not list."""
    allowed: set[str] | None = None
    for condition in filters:
        if condition.field != "storage_name" or condition.op not in ("eq", "in"):
            continue
        values = condition.value if condition.op == "in" else [condition.value]
        keys = {value for value in values if isinstance(value, str)}
        allowed = keys if allowed is None else allowed & keys
    if not allowed or len(allowed) > MAX_STORAGE_KEYS:
        raise DatasetError(
            f"Filter storage_name with eq or in (1 to {MAX_STORAGE_KEYS} names); "
            "describe_query_dataset lists them."
        )
    if any(is_secret_storage_key(key) or withheld(key) for key in allowed):
        raise DatasetError(
            "A storage_name that looks like a secret, or holds what you do not share (an "
            "address), cannot be queried."
        )
    return tuple(sorted(allowed))


def _field_row(entry: FieldDef, holds: frozenset[str], shares: frozenset[str]) -> dict[str, object]:
    return {
        "name": entry.name,
        "type": entry.type,
        "meaning": entry.meaning,
        "needs_permission": entry.permission,
        "needs_switch": entry.sharing,
        "you_may_read": (not entry.permission or entry.permission in holds)
        and entry.sharing in shares,
    }


async def _resolve(
    ctx: ToolContext, args: QueryDatasetInput
) -> tuple[DatasetDef, ResolvedQuery, dict[str, list[str]]]:
    """Gates first, then the budget, then whatever the field list needs. The last value are the
    filters Nautobot applies (IPAM datasets)."""
    static = _BY_NAME[args.dataset]
    query = ReportQuery(source="datasets", **args.model_dump(exclude={"term"}))
    holds, shares = await _held(ctx), _shared(ctx)
    check_base(static, holds=holds, shares=shares)
    check_named(static, query, holds=holds, shares=shares)
    if not _may_read_custom(ctx) and args.dataset in _CUSTOM_DATASETS:
        if _wants_custom(query) and (query.select or query.metrics):
            raise DatasetError("A custom field needs the custom_fields data switch.")
    narrow: dict[str, list[str]] = {}
    if args.dataset == DEVICE_DATA.name:
        _storage_keys(query.filters, _detector(ctx))  # refused before anything is read
    if args.dataset in IPAM_DATASETS:
        if args.term:
            raise DatasetError("A glossary term names devices; it does not apply here.")
        query, narrow = prepare(args.dataset, query)
    await _reader(ctx).charge()
    dataset = await _definition(ctx, args.dataset, custom=_wants_custom(query))
    return dataset, resolve(dataset, _with_sources(query), holds=holds, shares=shares), narrow


def _with_sources(query: ReportQuery) -> ReportQuery:
    """A selected location value always comes with the location it is from."""
    missing = [
        name + SOURCE_SUFFIX
        for name in query.select
        if name.startswith(LOCATION_PREFIX)
        and not name.endswith(SOURCE_SUFFIX)
        and name + SOURCE_SUFFIX not in query.select
    ]
    return query.model_copy(update={"select": [*query.select, *missing]}) if missing else query


def _variant_notes(dataset: DatasetDef, resolved: ResolvedQuery) -> list[str]:
    """Says when a custom field key the query reads also exists on another object."""
    known = {f.name for f in dataset.fields}
    notes = []
    for name in sorted(resolved.fields):
        others = [o for o in variants(name, known) if o not in resolved.fields]
        if others:
            notes.append(f"The key of {name} is also in {', '.join(others)}, not read here.")
    return notes


async def _query_dataset(ctx: ToolContext, args: QueryDatasetInput) -> ToolOutput:
    try:
        dataset, resolved, narrow = await _resolve(ctx, args)
        names, ids = await _restriction(ctx, args)
        scope, keep = None, None
        if dataset.name == RUNS.name:  # rows are runs x devices: cap only what matches
            scope = run_scope(resolved.query.filters)
        if dataset.name in (RUNS.name, CONFIG_BACKUPS.name):
            keep = row_filter(dataset, resolved)
        stored = None
        if dataset.name == DEVICE_DATA.name:
            keys = _storage_keys(resolved.query.filters, _detector(ctx))
            addresses = ctx.sharing.allows(DataClass.ADDRESSES)
            stored = DeviceDataRequest(keys, addresses, ctx.redactor)
        loaded = await _reader(ctx).load(
            dataset.name, resolved.fields, names, ids, scope, keep, narrow, stored
        )
        result = run(dataset, resolved, loaded.rows)
    except DatasetError as exc:
        return ToolOutput(str(exc), is_error=True)
    ctx.audit_refs.update(loaded.refs)
    ctx.audit_refs.update(_device_refs(args, loaded.device_ids))
    columns = [c.key for c in result.columns]
    notes = [*loaded.notes, *_variant_notes(dataset, resolved)]
    if args.term:
        notes.append(f"Only the devices of the glossary term '{args.term}' ({len(ids or ())}).")
    if args.dataset in _CUSTOM_DATASETS and not args.select and not _may_read_custom(ctx):
        notes.append("Custom fields are left out: they need the custom field switch.")
    if resolved.omitted:
        omitted = "; ".join(f"{name} needs {need}" for name, need in resolved.omitted.items())
        notes.append(f"Left out: {omitted}.")
    return await publish_table(
        ctx,
        [dict(zip(columns, row, strict=True)) for row in result.rows],
        kind="dataset",
        data_class=[_DATA_CLASSES[s] for s in resolved.sharing | loaded.data_classes],
        permissions=resolved.permissions | loaded.permissions,
        source_truncated=result.truncated,
        note=" ".join(notes) or None,
        extra={"dataset": dataset.name},
    )


async def _restriction(
    ctx: ToolContext, args: QueryDatasetInput
) -> tuple[set[str] | None, set[str] | None]:
    """Which device names to load and which ids to keep (``None`` = no restriction)."""
    names = _named_devices(args)
    if args.term is None:
        return names, None
    selected = await term_device_ids(ctx, await _reader(ctx).inventory(), args.term)
    term_names = set(selected.values())
    return (term_names if names is None else names & term_names), set(selected)


def _named_devices(args: QueryDatasetInput) -> set[str] | None:
    """The device names the filters allow, or ``None`` when they do not restrict the names, so
    that a question about one device does not load the whole inventory."""
    allowed: set[str] | None = None
    for condition in args.filters:
        if condition.field != "device_name" or condition.op not in ("eq", "in"):
            continue
        values = condition.value if condition.op == "in" else [condition.value]
        names = {value for value in values if isinstance(value, str)}
        allowed = names if allowed is None else allowed & names
    return allowed


def _device_refs(args: QueryDatasetInput, device_ids: object) -> set[str]:
    """``config:<device id>`` (or ``device:``) when the query is about one named device."""
    kind = "config" if args.dataset == CONFIG_BACKUPS.name else "device"
    return {
        f"{kind}:{device_ids[f.value]}"  # type: ignore[index]
        for f in args.filters
        if f.field == "device_name" and f.op == "eq" and f.value in device_ids  # type: ignore[operator]
    }


def build_dataset_tools() -> tuple[Tool, ...]:
    return (
        Tool(
            "list_query_datasets",
            "The datasets query_dataset can answer questions over. Use it when no specialised "
            "tool answers a 'when, which, how many' question. Needs no switch; names and "
            "descriptions only.",
            ListQueryDatasetsInput,
            _list_query_datasets,
        ),
        Tool(
            "describe_query_dataset",
            "The fields of one dataset with their type, meaning and what each needs. Read it "
            "before query_dataset. Needs the inventory data switch (prefixes and ip_addresses: the "
            "addresses switch; device_data also the content switch); custom fields also need the "
            "custom field switch.",
            DescribeQueryDatasetInput,
            _describe_query_dataset,
        ),
        Tool(
            "query_dataset",
            "Filter, sort, count and group the rows of a dataset, for example config_backups: "
            "when a backup was last checked and when the configuration last changed, which devices "
            "have no backup. Or devices: by custom field, end of support date, tenant, status, "
            "device type, manufacturer, rack or tag. "
            "Or runs: per workflow run and device whether it failed, at which step and why, or "
            "was not in the run. Or device_data: values that workflows stored per device with "
            "Store in DB (filter storage_name). Or prefixes and ip_addresses: by their custom "
            "fields (for example the last scan), namespace, status or tag. Needs the inventory "
            "data switch, or for prefixes and ip_addresses the addresses switch; backup fields, "
            "failure codes and messages and device_data also need the content switch, custom "
            "fields the custom field switch, serials, asset tags and addresses the addresses "
            "switch.",
            QueryDatasetInput,
            _query_dataset,
        ),
    )

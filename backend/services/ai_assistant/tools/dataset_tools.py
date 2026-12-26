"""``list_query_datasets`` / ``describe_query_dataset`` / ``query_dataset`` (GENERIC_QUERY.md §66).

Pure reads. The model picks a dataset and writes a declarative query; field names, permissions
and switches are checked before any row is loaded.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from models.reports import Filter, Metric, OrderBy, ReportQuery
from services.ai_assistant.data_sharing import DataClass
from services.ai_assistant.dataset_reader import DatasetReader
from services.ai_assistant.tools.base import Tool, ToolContext, ToolOutput
from services.ai_assistant.tools.output import json_output, no_access
from services.ai_assistant.tools.result_publish import publish_table
from services.datasets.config_backups import CONFIG_BACKUPS
from services.datasets.definition import DatasetDef
from services.datasets.query import DatasetError, resolve, run

DATASET_READER_KEY = "dataset_reader"
DATASETS: tuple[DatasetDef, ...] = (CONFIG_BACKUPS,)
_BY_NAME = {d.name: d for d in DATASETS}
_DATA_CLASSES = {"inventory": DataClass.INVENTORY, "content": DataClass.CONTENT}
DatasetName = Literal["config_backups"]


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
        max_length=20,
        description="Columns to return; empty = every field you may read. Not with metrics.",
    )
    filters: list[Filter] = Field(
        default_factory=list,
        max_length=20,
        description="All must match (AND). For OR on one field use op 'in'.",
    )
    group_by: list[str] = Field(default_factory=list, max_length=3)
    metrics: list[Metric] = Field(
        default_factory=list,
        max_length=10,
        description="Summaries: count, count_devices (distinct devices), min, max, ...",
    )
    order_by: list[OrderBy] = Field(default_factory=list, max_length=5)
    limit: int = Field(default=200, ge=1, le=5000)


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


async def _describe_query_dataset(ctx: ToolContext, args: DescribeQueryDatasetInput) -> ToolOutput:
    holds = await _held(ctx)
    dataset = _BY_NAME[args.dataset]
    if not dataset.base_permissions <= holds:
        return no_access("You cannot query this dataset (missing permission).")
    fields = [
        {
            "name": f.name,
            "type": f.type,
            "meaning": f.meaning,
            "needs_permission": f.permission,
            "needs_switch": f.sharing,
            "you_may_read": (not f.permission or f.permission in holds)
            and f.sharing in _shared(ctx),
        }
        for f in dataset.fields
    ]
    return json_output(
        ctx, {"dataset": dataset.name, "description": dataset.description, "fields": fields}
    )


async def _query_dataset(ctx: ToolContext, args: QueryDatasetInput) -> ToolOutput:
    dataset = _BY_NAME[args.dataset]
    query = ReportQuery(source="datasets", **args.model_dump())
    try:
        resolved = resolve(dataset, query, holds=await _held(ctx), shares=_shared(ctx))
        loaded = await _reader(ctx).load(dataset.name, resolved.fields, _named_devices(args))
        result = run(dataset, resolved, loaded.rows)
    except DatasetError as exc:
        return ToolOutput(str(exc), is_error=True)
    ctx.audit_refs.update(loaded.refs)
    ctx.audit_refs.update(_device_refs(args, loaded.device_ids))
    columns = [c.key for c in result.columns]
    notes = list(loaded.notes)
    if resolved.omitted:
        omitted = "; ".join(f"{name} needs {need}" for name, need in resolved.omitted.items())
        notes.append(f"Left out: {omitted}.")
    return await publish_table(
        ctx,
        [dict(zip(columns, row, strict=True)) for row in result.rows],
        kind="dataset",
        data_class=[_DATA_CLASSES[s] for s in resolved.sharing],
        permissions=resolved.permissions,
        source_truncated=result.truncated,
        note=" ".join(notes) or None,
        extra={"dataset": dataset.name},
    )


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
    """``config:<device id>`` when the query is about one named device."""
    return {
        f"config:{device_ids[f.value]}"  # type: ignore[index]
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
            "before query_dataset. Needs no switch; field definitions only.",
            DescribeQueryDatasetInput,
            _describe_query_dataset,
        ),
        Tool(
            "query_dataset",
            "Filter, sort, count and group the rows of a dataset, for example config_backups: "
            "when a backup was last checked and when the configuration last changed, which devices "
            "have no backup, how many per location. It reads current data only. Needs the "
            "inventory data switch; backup fields also need the content switch.",
            QueryDatasetInput,
            _query_dataset,
        ),
    )

"""The stored runs a user may see, reduced to what the dataset ``runs`` needs."""

from __future__ import annotations

import logging
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import UTC
from typing import Any

from sqlalchemy.orm import Session

from core.database import SessionLocal
from core.models.runs import WorkflowRun
from core.models.workflows import Workflow
from repositories.run_repository import RunRepository
from repositories.workflow_repository import WorkflowRepository
from services.datasets.runs import RUN_WINDOW, RunScope, RunSeen, StepSeen, step_seen
from services.execution.step_runner.graph_resolution import resolve_disabled_steps, resolve_funnels

logger = logging.getLogger(__name__)

_STORE_STEP = "store-in-db"


@dataclass(frozen=True)
class _Canvas:
    name: str
    edges: tuple[tuple[str, str, str], ...]
    markers: frozenset[str] | None


def load_run_history(
    user_id: int, scope: RunScope, marker_keys: Collection[str] | None
) -> list[RunSeen]:
    """At most ``RUN_WINDOW`` runs of the visible workflows that match ``scope``, newest first.
    Blocking.

    ``marker_keys`` are the repositories\' backup marker keys, ``None`` when unknown. The caller
    has checked ``workflow_runs:read``."""
    with SessionLocal() as db:
        return run_history(db, user_id, scope, marker_keys)


def run_history(
    db: Session, user_id: int, scope: RunScope, marker_keys: Collection[str] | None
) -> list[RunSeen]:
    workflows: dict[int, _Canvas] = {}
    for workflow, _creator in WorkflowRepository(db).list_accessible(user_id):
        if scope.workflows is not None and workflow.name not in scope.workflows:
            continue
        if scope.workflow_ids is not None and workflow.id not in scope.workflow_ids:
            continue
        nodes, edges = _graph(workflow)
        markers = None if marker_keys is None else _marker_nodes(nodes, marker_keys)
        if scope.backup_workflow is not None and bool(markers) != scope.backup_workflow:
            continue
        workflows[workflow.id] = _Canvas(workflow.name, edges, markers)
    repository = RunRepository(db)
    ranked = repository.list_ranked_runs(
        user_id,
        workflows,
        run_ids=scope.run_ids,
        statuses=scope.statuses,
        triggers=scope.triggers,
        ranks=scope.ranks,
        max_rank=scope.max_rank,
        started_from=scope.started_from,
        started_to=scope.started_to,
        limit=RUN_WINDOW,
    )
    steps = _steps(repository, [run.id for run, _rank in ranked])
    found = [_seen(run, rank, workflows[run.workflow_id], steps[run.id]) for run, rank in ranked]
    return sorted(found, key=lambda r: (r.started is not None, r.started, r.run_id), reverse=True)


def _steps(repository: RunRepository, run_ids: list[int]) -> dict[int, list[StepSeen]]:
    steps: dict[int, list[StepSeen]] = {run_id: [] for run_id in run_ids}
    if not run_ids:
        return steps
    for row in repository.iter_step_result_rows(run_ids):
        steps[row.run_id].append(
            step_seen(
                node_id=row.step_node_id,
                step_type=row.step_type,
                name=row.step_name,
                status=row.status,
                failure=row.failure,
                error_message=row.error_message,
                output=row.output,
            )
        )
    return steps


def _seen(run: WorkflowRun, rank: int, canvas: _Canvas, steps: list[StepSeen]) -> RunSeen:
    started = run.started_at or run.created_at
    if started is not None and started.tzinfo is None:
        started = started.replace(tzinfo=UTC)
    return RunSeen(
        run.id,
        run.workflow_id,
        canvas.name,
        run.trigger_type,
        run.status,
        started,
        rank,
        run.error_category,
        tuple(steps),
        canvas.edges,
        canvas.markers,
    )


def _graph(workflow: Workflow) -> tuple[list[dict[str, Any]], tuple[tuple[str, str, str], ...]]:
    """The canvas as the runner walks it (funnels and disabled steps spliced out). Entries that
    are no canvas node or edge are dropped, so one broken workflow cannot fail the query."""
    nodes = [
        n
        for n in workflow.canvas_nodes or []
        if isinstance(n, dict) and "id" in n and isinstance(n.get("data") or {}, dict)
    ]
    edges = [e for e in workflow.canvas_edges or [] if isinstance(e, dict)]
    try:
        nodes, edges = resolve_disabled_steps(*resolve_funnels(nodes, edges))
    except AttributeError, KeyError, TypeError, ValueError:  # keep the canvas as saved
        logger.debug("run dataset: canvas of workflow %s not resolved", workflow.id)
    return nodes, tuple(
        (
            str(e.get("source") or ""),
            str(e.get("sourceHandle") or "success"),
            str(e.get("target") or ""),
        )
        for e in edges
    )


def _marker_nodes(nodes: list[dict[str, Any]], keys: Collection[str]) -> frozenset[str]:
    found = set()
    for node in nodes:
        data = node.get("data")
        if not isinstance(data, Mapping) or data.get("kind") != _STORE_STEP:
            continue
        config = data.get("pluginConfig")
        key = config.get("storage_key") if isinstance(config, Mapping) else None
        if str(key or "").strip() in keys:
            found.add(str(node.get("id")))
    return frozenset(found)

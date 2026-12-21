"""Executes all steps of a workflow run in topological order.

Returns True when all steps succeed, False when any step fails (remaining steps
are marked skipped). Returns FanOutSignal when an inventory step requests
per-device fan-out via Hatchet child workflows. Never raises — the caller
(Hatchet step) decides how to interpret the return value.
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from sqlalchemy.orm import Session

import services.execution.step_runner.graph_resolution as _gr
import services.execution.step_runner.subgraph as _subgraph
from core.config import settings
from core.models.runs import WorkflowRun, WorkflowStepResult
from core.models.workflows import Workflow
from models.failure import failure_for_step_exception, failure_to_json
from models.plugins import PluginDefinition
from models.workflow_context import Capability, StepOutcome, WorkflowContext
from repositories.plugin_repository import PluginRepository
from repositories.run_repository import RunRepository, StepResultExistsError
from services.artifacts import FilesystemArtifactService
from services.auth.step_permission_service import StepPermissionService
from services.execution.graph import (
    downstream_node_ids,
    find_join_node_id,
    topological_generations,
)
from services.execution.output_cap import cap_persisted_output
from services.execution.run_events_reporter import RunEventContext, bound_run_event_context
from services.execution.step_result_status import derive_step_result_status
from services.execution.step_runner.progress import SubgraphProgressSink
from services.execution.step_runner.signals import (
    FanOutSignal,
    RunAlreadyStarted,
    StepPermissionDenied,
    classify_step_exception,
)
from services.network.netmiko.session_pool import DeviceSessionPool
from services.plugin_registry.plugin_registry_service import PluginRegistryService
from services.workflow_context.guards import (
    effective_produces,
    post_step_guard,
    pre_step_guard,
)
from services.workflow_context.merge import merge_workflow_contexts
from services.workflow_context.registry import capability_spec_from_plugin
from services.workflow_context.run_inputs import seed_run_input_bag
from services.workflow_context.secret_fields import (
    redact_secrets_in_data,
    scrub_known_secrets,
    with_run_secret_scope,
)

logger = logging.getLogger(__name__)


def _outcome_failure(outcomes: list[StepOutcome]) -> dict[str, Any] | None:
    """The step-level cause of the first outcome that reports one."""
    return next((failure_to_json(o.failure) for o in outcomes if o.failure is not None), None)


@lru_cache(maxsize=1)
def _plugin_registry_service() -> PluginRegistryService:
    service = PluginRegistryService(PluginRepository(plugins_file=settings.plugins_file))
    service.load_registry()
    return service


class StepRunner:
    """Executes the steps of one execution segment (a phase-1 walk, a phase-4
    post-join resume, or a fan-out child's subgraph).

    Owns a ``DeviceSessionPool`` (``self.device_sessions``) scoped to that
    segment. Ownership rule: whoever instantiates ``StepRunner`` must
    ``finally: await runner.close_device_sessions()`` — see
    doc/WORKFLOW-STEPS.md "Device sessions" for the three call sites.
    """

    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = RunRepository(db)
        self.artifact_service = FilesystemArtifactService(settings.data_directory)
        self.plugin_registry = _plugin_registry_service()
        self.device_sessions = DeviceSessionPool(
            max_workers=settings.netmiko_pool_workers,
            enabled=settings.netmiko_session_pooling,
        )
        # Serializes writes on self.db across concurrently-scheduled sibling
        # branches (see doc/HOWTO_BUILD_WORKFLOWS.md "independent branches run
        # concurrently"). A Session isn't safe for interleaved concurrent use,
        # but every RunRepository write already self-commits, so a lock around
        # just the write — not the surrounding step execution — is enough.
        self._db_lock = asyncio.Lock()

    async def close_device_sessions(self) -> None:
        """Disconnect everything and shut down the pool's thread executor.
        Idempotent — safe to call even if the pool was never used."""
        await self.device_sessions.close()

    async def _cancel_requested(self, run: WorkflowRun) -> bool:
        """True when the run row says ``cancelled`` (cooperative cancel, C1-03)."""
        async with self._db_lock:
            self.db.refresh(run)
        return run.status == "cancelled"

    async def _persist_step_result(self, step_result: WorkflowStepResult, **fields: Any) -> None:
        async with self._db_lock:
            self.repo.update_step_result(step_result, **fields)

    @with_run_secret_scope
    async def execute_all(self, *, run: WorkflowRun, workflow: Workflow) -> bool | FanOutSignal:
        """Execute every step in dependency order.

        Nodes with no dependency on one another (siblings in the same
        topological generation — see ``services.execution.graph.
        topological_generations``) run concurrently; a node only starts once
        every generation before it has finished. See
        doc/HOWTO_BUILD_WORKFLOWS.md "independent branches run concurrently".

        Returns True on full success, False when any step fails (remaining steps
        are marked skipped) or when any step's own device outcome indicates
        failure — including a downstream step that never ran because every
        device that could have reached it was lost to an earlier failure (see
        ``run_node_in_sequence``). Returns FanOutSignal when an inventory step
        embeds ``_fan_out.enabled`` in its outcome context — the caller must
        handle dispatching child workflows and aggregating results.
        """
        nodes, edges = self.load_execution_graph(workflow)

        # At-most-once: steps have device side effects and no idempotency token, so a
        # redelivered task (or a dashboard "Replay") must never walk the graph again (C1-16).
        if self.repo.get_step_results_for_run(run.id):
            raise RunAlreadyStarted(f"run {run.id} already has step results")

        ordered_nodes = self.build_execution_plan(nodes, edges)
        try:
            step_results = self.create_pending_step_results(
                run_id=run.id, ordered_nodes=ordered_nodes
            )
        except StepResultExistsError as exc:
            # lost the race with an overlapping delivery (unique run/node index)
            raise RunAlreadyStarted(f"run {run.id} is already being executed") from exc
        generations = topological_generations(ordered_nodes, edges)

        # node_id -> outcome_name -> WorkflowContext
        step_outcomes: dict[str, dict[str, WorkflowContext]] = {}
        blocked_nodes: set[str] = set()
        failed = False
        any_reported_failure = False

        for wave in generations:
            if not failed and await self._cancel_requested(run):
                # The operator cancelled; the row is already 'cancelled' and sticky (C1-03).
                failed = True
            if failed:
                for node in wave:
                    await self._persist_step_result(step_results[node["id"]], status="skipped")
                continue

            wave_failed, wave_reported_failure = await self._run_wave(
                wave=wave,
                run=run,
                workflow=workflow,
                edges=edges,
                step_outcomes=step_outcomes,
                step_results=step_results,
                blocked_nodes=blocked_nodes,
            )
            if wave_failed:
                failed = True
                continue
            if wave_reported_failure:
                any_reported_failure = True

            # Check if any node in this wave requested fan-out (in wave order
            # — deterministic, matching the flat walk's "first one wins" when
            # only one fan-out point is handled per execute_all call). When
            # one does, stop here and hand control back to the orchestrator,
            # which dispatches children and (when a fan-in node exists)
            # resumes execution after the join.
            for node in wave:
                node_id = node.get("id", "")
                success_ctx = step_outcomes.get(node_id, {}).get("success")
                if success_ctx and success_ctx.metadata.get("_fan_out", {}).get("enabled"):
                    fan_out_config = dict(success_ctx.metadata["_fan_out"])
                    join_node_id = find_join_node_id(node_id, nodes, edges)
                    logger.info(
                        "Fan-out requested node_id=%s mode=%s join_node_id=%s run_id=%s",
                        node_id,
                        fan_out_config.get("mode"),
                        join_node_id,
                        run.id,
                    )
                    return FanOutSignal(
                        inventory_node_id=node_id,
                        fan_out_config=fan_out_config,
                        inventory_outcome=success_ctx,
                        step_outcomes=dict(step_outcomes),
                        join_node_id=join_node_id,
                    )

        return not (failed or any_reported_failure)

    async def _run_wave(
        self,
        *,
        wave: list[dict[str, Any]],
        run: WorkflowRun,
        workflow: Workflow,
        edges: list[dict[str, Any]],
        step_outcomes: dict[str, dict[str, WorkflowContext]],
        step_results: dict[str, WorkflowStepResult],
        blocked_nodes: set[str],
    ) -> tuple[bool, bool]:
        """Run one topological generation's nodes concurrently.

        Shared by ``execute_all`` and ``resume_after_join`` — the one place
        ``asyncio.gather`` is used over sibling nodes. Safe because nodes in
        one generation never depend on each other, so their
        ``step_outcomes``/``blocked_nodes`` writes never collide and never
        race a read of the same key (see doc/plans/PARALLEL_EXEC.md).

        Returns ``(failed, any_reported_failure)`` aggregated across the wave,
        same meaning as ``run_node_in_sequence``'s per-node return. Uses
        ``return_exceptions=True`` so one sibling's unexpected exception
        (a bug, not a step-level failure — those are already caught inside
        ``run_node_in_sequence``) doesn't strand or cancel the others; it is
        re-raised once every sibling in the wave has finished, matching the
        "an unexpected exception aborts the whole run" contract this had
        before waves existed, just deferred until the wave completes.
        """
        results = await asyncio.gather(
            *(
                self.run_node_in_sequence(
                    node=node,
                    run=run,
                    workflow=workflow,
                    edges=edges,
                    step_outcomes=step_outcomes,
                    step_result=step_results[node["id"]],
                    blocked_nodes=blocked_nodes,
                )
                for node in wave
            ),
            return_exceptions=True,
        )

        failed = False
        any_reported_failure = False
        pending_exception: BaseException | None = None
        for outcome in results:
            if isinstance(outcome, BaseException):
                failed = True
                if pending_exception is None:
                    pending_exception = outcome
                continue
            raised, indicates_failure = outcome
            if raised:
                failed = True
            elif indicates_failure:
                any_reported_failure = True

        if pending_exception is not None:
            raise pending_exception

        return failed, any_reported_failure

    def build_execution_plan(
        self, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Return canvas nodes in dependency (topological) order.

        Canvas decorations (``executable: false`` in the plugin registry) are
        excluded — they persist on the canvas for layout only and never run.

        Public entry point for callers that drive the walk themselves, e.g. the
        Hatchet task's debug-mode per-node loop (`hatchet/workflows/workflow_run.py`).
        """
        return self._topological_sort(nodes, edges)

    def load_execution_graph(
        self, workflow: Workflow
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Read canvas_nodes/canvas_edges and resolve disabled + funnel nodes
        before any caller sees them — the single point where the raw persisted
        graph becomes the graph StepRunner actually walks.

        Public — external drivers that read a Workflow's canvas and walk it
        themselves must call this instead of reading ``canvas_nodes``/
        ``canvas_edges`` directly, so they see the same resolved graph
        as execute_all/resume_after_join/execute_subgraph. The Hatchet
        debug-mode per-node loop (``hatchet/workflows/workflow_run.py``) is
        the one such caller today — see ``build_execution_plan``'s docstring
        for the same "callers that drive the walk themselves" contract.
        """
        nodes: list[dict[str, Any]] = workflow.canvas_nodes or []
        edges: list[dict[str, Any]] = workflow.canvas_edges or []
        # Funnels first: `resolve_funnels` asserts each funnel has exactly one
        # outgoing edge (guaranteed by save-time validation on the raw graph).
        # Resolving disabled steps first could drop that edge (a disabled
        # terminal step behind a funnel) or rewire a funnel into another funnel,
        # making funnel resolution raise mid-run. Order matters.
        nodes, edges = _gr.resolve_funnels(nodes, edges)
        nodes, edges = _gr.resolve_disabled_steps(nodes, edges)
        # Stop-here last: it truncates on the fully-resolved graph, so a
        # disabled step or funnel feeding a stop-here node is already
        # accounted for before deciding what's downstream of it.
        return _gr.resolve_stop_here(nodes, edges)

    # Graph-resolution primitives live in ``graph_resolution.py`` (pure, no
    # StepRunner state). These thin wrappers are kept so external and test
    # callers of ``StepRunner._resolve_funnels`` / ``._resolve_disabled_steps``
    # / ``._is_executable_node`` keep working unchanged — pure delegation.
    _resolve_disabled_steps = staticmethod(_gr.resolve_disabled_steps)
    _resolve_funnels = staticmethod(_gr.resolve_funnels)
    _resolve_stop_here = staticmethod(_gr.resolve_stop_here)

    def _is_executable_node(self, node: dict[str, Any]) -> bool:
        return _gr.is_executable_node(node, self.plugin_registry)

    def create_pending_step_results(
        self, *, run_id: int, ordered_nodes: list[dict[str, Any]]
    ) -> dict[str, WorkflowStepResult]:
        """Pre-create a pending WorkflowStepResult row for every node in the plan."""
        step_results: dict[str, WorkflowStepResult] = {}
        for node in ordered_nodes:
            node_id: str = node.get("id", "")
            node_data: dict[str, Any] = node.get("data", {})
            step_type: str = node_data.get("kind", "unknown")
            step_name: str = node_data.get("title", step_type)
            step_results[node_id] = self.repo.create_step_result(
                run_id=run_id,
                step_node_id=node_id,
                step_type=step_type,
                step_name=step_name,
            )
        return step_results

    def _step_requires_devices(self, step_type: str) -> bool:
        """True when this step's registry entry declares it needs devices
        (``requires: [identity, ...]``) rather than being device-agnostic."""
        plugin = self.plugin_registry.get_plugin(step_type)
        if plugin is None:
            return False
        return Capability.IDENTITY in capability_spec_from_plugin(plugin).requires

    @staticmethod
    def _blocked_by_upstream_failure(
        node_id: str,
        edges: list[dict[str, Any]],
        step_outcomes: dict[str, dict[str, WorkflowContext]],
        blocked_nodes: set[str],
    ) -> bool:
        """True when every device that could have reached this node was lost
        to a real upstream failure — not merely because an inventory step (or
        a filter) legitimately matched zero devices. Distinguishing the two
        matters: a run shouldn't read as failed just because a filter matched
        nothing, only when something actually failed upstream.

        A node counts as blocked when at least one parent edge shows failure
        evidence (the parent's own ``failure`` outcome has devices, or the
        parent itself was already blocked) and none of its parent edges
        actually delivered devices.
        """
        parent_edges = [edge for edge in edges if edge.get("target") == node_id]
        if not parent_edges:
            return False

        saw_devices = False
        saw_failure_evidence = False
        for edge in parent_edges:
            source_id = edge.get("source", "")
            if source_id in blocked_nodes:
                saw_failure_evidence = True
                continue
            outcome_name = edge.get("sourceHandle") or "success"
            parent_outcomes = step_outcomes.get(source_id) or {}
            outcome_ctx = parent_outcomes.get(outcome_name)
            if outcome_ctx is not None and outcome_ctx.devices:
                saw_devices = True
            failure_ctx = parent_outcomes.get("failure")
            if failure_ctx is not None and failure_ctx.devices:
                saw_failure_evidence = True

        return saw_failure_evidence and not saw_devices

    async def run_node_in_sequence(
        self,
        *,
        node: dict[str, Any],
        run: WorkflowRun,
        workflow: Workflow,
        edges: list[dict[str, Any]],
        step_outcomes: dict[str, dict[str, WorkflowContext]],
        step_result: WorkflowStepResult,
        blocked_nodes: set[str],
    ) -> tuple[bool, bool]:
        """Run one node in a topological walk, handling the "blocked by an
        upstream device failure" pre-check before invoking the executor.

        Shared by ``execute_all``, ``resume_after_join``, and the Hatchet
        orchestrator's per-node loop so the check applies identically
        everywhere a canvas node gets executed and persisted.

        Returns ``(raised_exception, step_indicates_failure)``:

        - ``raised_exception``: the executor raised — callers should hard-stop
          (blanket-skip all remaining nodes), matching prior behaviour.
        - ``step_indicates_failure``: this node was skipped because every
          device that could have reached it was lost upstream, or it ran and
          failed for every device it saw. Either way the run's final status
          should be "failed" — but execution should keep going, since an
          independent branch (e.g. a failure-handler wired to the failing
          step's own ``failure`` handle) may still have real work to do.
        """
        node_id = node.get("id", "")
        step_type = (node.get("data", {}) or {}).get("kind", "unknown")

        if self._step_requires_devices(step_type) and self._blocked_by_upstream_failure(
            node_id, edges, step_outcomes, blocked_nodes
        ):
            await self._persist_step_result(step_result, status="skipped")
            blocked_nodes.add(node_id)
            logger.info(
                "Step skipped (blocked by upstream device failure) node_id=%s type=%s run_id=%s",
                node_id,
                step_type,
                run.id,
            )
            return False, True

        ok = await self._execute_and_persist_node(
            node=node,
            run=run,
            workflow=workflow,
            edges=edges,
            step_outcomes=step_outcomes,
            step_result=step_result,
        )
        if not ok:
            return True, True
        return False, step_result.status == "failed"

    async def _execute_and_persist_node(
        self,
        *,
        node: dict[str, Any],
        run: WorkflowRun,
        workflow: Workflow,
        edges: list[dict[str, Any]],
        step_outcomes: dict[str, dict[str, WorkflowContext]],
        step_result: WorkflowStepResult,
    ) -> bool:
        """Execute one node, store its outcomes, and persist its step result.

        Returns True when the step ran (even with device-level failures, e.g. a
        ``partial`` outcome) and False only when the executor raised. Shared by
        ``execute_all`` and ``resume_after_join`` so the dispatch/guard/serialize
        logic lives in exactly one place.
        """
        node_id = node.get("id", "")
        node_data = node.get("data", {})
        step_type = node_data.get("kind", "unknown")
        step_config: dict[str, Any] = node_data.get("pluginConfig", {})

        await self._persist_step_result(
            step_result,
            status="running",
            started_at=datetime.now(UTC),
        )
        logger.info(
            "Step started node_id=%s type=%s run_id=%s",
            node_id,
            step_type,
            run.id,
        )

        try:
            input_context = self._assemble_input_context(
                run=run,
                workflow=workflow,
                node_id=node_id,
                edges=edges,
                step_outcomes=step_outcomes,
            )
            # Live run events (connect attempts/retries) emitted while this
            # node executes are attributed to it — see run_events_reporter.
            with bound_run_event_context(RunEventContext(run_id=run.id, node_id=node_id)):
                outcomes = await self._execute_step(
                    step_type=step_type,
                    config=step_config,
                    context=input_context,
                    run=run,
                    node_id=node_id,
                )
            outcomes = self._seed_run_inputs(run, outcomes)
            self._store_step_outcomes(step_outcomes, node_id, outcomes)

            persisted_output = self._serialize_outcomes(outcomes)
            step_status = derive_step_result_status(
                outcomes=outcomes,
                input_context=input_context,
            )
            await self._persist_step_result(
                step_result,
                status=step_status,
                output=persisted_output,
                failure=_outcome_failure(outcomes),
                finished_at=datetime.now(UTC),
            )
            summaries = "; ".join(f"{o.name}: {o.summary}" for o in outcomes if o.summary)
            logger.info(
                "Step finished node_id=%s type=%s status=%s%s",
                node_id,
                step_type,
                step_status,
                f" summary={summaries}" if summaries else "",
            )
            return True
        except Exception as exc:
            error_id = str(uuid.uuid4())
            category, message = classify_step_exception(exc)
            logger.error(
                "Step failed node_id=%s type=%s run_id=%s error_id=%s category=%s",
                node_id,
                step_type,
                run.id,
                error_id,
                category,
                exc_info=True,
                extra={"error_id": error_id},
            )
            await self._persist_step_result(
                step_result,
                status="failed",
                error_message=scrub_known_secrets(message)[:4000],
                error_category=category,
                error_id=error_id,
                failure=failure_to_json(failure_for_step_exception(exc, category=category)),
                finished_at=datetime.now(UTC),
            )
            return False

    @with_run_secret_scope
    async def resume_after_join(
        self,
        *,
        run: WorkflowRun,
        workflow: Workflow,
        merged_outcomes: dict[str, dict[str, WorkflowContext]],
        join_node_id: str,
    ) -> bool:
        """Run the fan-in node and everything downstream of it exactly once.

        Called by the orchestrator after all fan-out children complete. The
        ``merged_outcomes`` map (node_id -> outcome_name -> merged WorkflowContext)
        must contain every node that is a parent of the join — typically the
        boundary child nodes plus the inventory node — so ``_assemble_input_context``
        can resolve the fan-in node's inputs from the fanned-in device union.

        Writes/updates WorkflowStepResult rows for the post-join nodes on the
        parent run. Returns True when every post-join step ran without raising
        and without every device failing outright (device-level ``partial``
        results still count as success here, matching the proceed-with-survivors
        policy). A post-join node whose merged input is empty because every
        device failed earlier in the (already-merged) child branch is marked
        "skipped" rather than a trivial success — see
        ``run_node_in_sequence``/``_blocked_by_upstream_failure``. Note:
        ``blocked_nodes`` starts empty here, so this does not see failures from
        nodes that ran before the fan-out point in the same graph — an
        unusual shape in practice (post-join nodes are fed by the fanned-in
        device union, not pre-fan-out context).

        Like ``execute_all``, independent post-join siblings run concurrently
        — see ``_run_wave``.
        """
        nodes, edges = self.load_execution_graph(workflow)
        ordered_nodes = self._topological_sort(nodes, edges)

        post_join_ids = {join_node_id} | downstream_node_ids(join_node_id, nodes, edges)
        post_join_nodes = [n for n in ordered_nodes if n.get("id", "") in post_join_ids]

        # Seed prior outcomes from the children so the fan-in node's parents resolve.
        step_outcomes: dict[str, dict[str, WorkflowContext]] = {
            node_id: dict(outcomes) for node_id, outcomes in merged_outcomes.items()
        }

        step_result_by_node: dict[str, WorkflowStepResult] = {
            sr.step_node_id: sr for sr in self.repo.get_step_results_for_run(run.id)
        }
        # Resolve every post-join node's row up front (sequential, before any
        # wave runs concurrently) — mirrors execute_all's create_pending_step_results.
        step_results: dict[str, WorkflowStepResult] = {}
        for node in post_join_nodes:
            node_id = node["id"]
            step_result = step_result_by_node.get(node_id)
            if step_result is None:
                node_data = node.get("data", {})
                try:
                    step_result = self.repo.create_step_result(
                        run_id=run.id,
                        step_node_id=node_id,
                        step_type=node_data.get("kind", "unknown"),
                        step_name=node_data.get("title", node_data.get("kind", "unknown")),
                    )
                except StepResultExistsError as exc:
                    raise RunAlreadyStarted(f"run {run.id} is already being resumed") from exc
            step_results[node_id] = step_result

        generations = topological_generations(post_join_nodes, edges)

        blocked_nodes: set[str] = set()
        failed = False
        any_reported_failure = False
        for wave in generations:
            if not failed and await self._cancel_requested(run):
                failed = True
            if failed:
                for node in wave:
                    await self._persist_step_result(step_results[node["id"]], status="skipped")
                continue

            wave_failed, wave_reported_failure = await self._run_wave(
                wave=wave,
                run=run,
                workflow=workflow,
                edges=edges,
                step_outcomes=step_outcomes,
                step_results=step_results,
                blocked_nodes=blocked_nodes,
            )
            if wave_failed:
                failed = True
                continue
            if wave_reported_failure:
                any_reported_failure = True

        return not (failed or any_reported_failure)

    @with_run_secret_scope
    async def execute_subgraph(
        self,
        *,
        run: WorkflowRun,
        workflow: Workflow,
        initial_context: WorkflowContext,
        inventory_node_id: str,
        allowed_node_ids: set[str],
        progress: SubgraphProgressSink | None = None,
        child_index: int | None = None,
    ) -> tuple[dict[str, dict[str, WorkflowContext]], dict[str, dict[str, str]]]:
        """Run only the downstream subgraph without writing WorkflowStepResult
        records — see ``subgraph.run_subgraph``. Used by fan-out child workflows;
        the parent aggregates and persists the returned step outcomes. ``progress``
        optionally reports live per-node state (see ``step_runner.progress``).
        """
        return await _subgraph.run_subgraph(
            self,
            run=run,
            workflow=workflow,
            initial_context=initial_context,
            inventory_node_id=inventory_node_id,
            allowed_node_ids=allowed_node_ids,
            progress=progress,
            child_index=child_index,
        )

    def _assemble_input_context(
        self,
        *,
        run: WorkflowRun,
        workflow: Workflow,
        node_id: str,
        edges: list[dict[str, Any]],
        step_outcomes: dict[str, dict[str, WorkflowContext]],
    ) -> WorkflowContext:
        parent_contexts: list[WorkflowContext] = []
        for edge in edges:
            if edge.get("target") != node_id:
                continue
            source_id = edge.get("source", "")
            outcome_name = edge.get("sourceHandle") or "success"
            parent_outcome = step_outcomes.get(source_id, {}).get(outcome_name)
            if parent_outcome is not None:
                parent_contexts.append(parent_outcome)

        if not parent_contexts:
            return WorkflowContext(run_id=run.uuid, workflow_id=str(workflow.id))

        return merge_workflow_contexts(parent_contexts)

    async def _assert_may_execute(
        self, *, plugin: PluginDefinition, config: dict[str, Any], run: WorkflowRun
    ) -> None:
        """Refuse to start a step the user this run acts for may no longer execute.

        The permissions were checked when the run started, but a run can outlive them (a Wait & Run
        approval hours later, a long fan-out, a role changed meanwhile), so they are read again
        right before the executor, for this step only. Only a step that needs a permission reads
        them, and each of those steps does something far heavier than a few indexed queries
        (``doc/plans/ENFORCE_RBAC.md``). Sibling steps share ``self.db``, hence the lock.

        A run for no user (its user was deleted since it started) executes nothing: every run is
        for someone, including a signed-webhook deploy, which runs as the user who staged it.
        """
        async with self._db_lock:
            denial = StepPermissionService(self.db).denial_for_step(
                run.triggered_by_id, plugin, config
            )
        if denial is not None:
            raise StepPermissionDenied(denial)

    async def _execute_step(
        self,
        *,
        step_type: str,
        config: dict[str, Any],
        context: WorkflowContext,
        run: WorkflowRun,
        node_id: str,
    ) -> list[StepOutcome]:
        from services.execution.step_registry import STEP_REGISTRY

        executor = STEP_REGISTRY.get(step_type)
        if executor is None:
            raise ValueError(f"Unknown step type: {step_type!r}")

        plugin = self.plugin_registry.get_plugin(step_type)
        if plugin is None:
            raise ValueError(f"Unknown plugin in registry: {step_type!r}")

        spec = capability_spec_from_plugin(plugin)
        pre_step_guard(spec=spec, context=context)
        await self._assert_may_execute(plugin=plugin, config=config, run=run)

        # Sibling branches may share DeviceContext objects (copy-on-write writers, C6R-01);
        # strict mode (CI) proves an executor never mutates what it was given.
        strict = os.environ.get("MANUS_STRICT_CONTEXT") == "1"
        before = context.model_dump(mode="json") if strict else None

        outcomes = await executor(
            config=config,
            context=context,
            run=run,
            artifact_service=self.artifact_service,
            node_id=node_id,
            device_sessions=self.device_sessions,
        )
        if strict and context.model_dump(mode="json") != before:
            raise RuntimeError(f"Step {step_type} mutated its input context")
        if not outcomes:
            raise RuntimeError(f"Step {step_type!r} returned no outcomes")

        post_step_guard(
            spec=spec,
            input_context=context,
            outcomes=outcomes,
            expected_produces=effective_produces(
                spec=spec,
                step_type=step_type,
                config=config,
            ),
        )
        return outcomes

    @staticmethod
    def _seed_run_inputs(run: WorkflowRun, outcomes: list[StepOutcome]) -> list[StepOutcome]:
        """Stamp WorkflowRun.run_inputs onto every device in each outcome's
        context — see services.workflow_context.run_inputs.seed_run_input_bag.
        No-op when the run declared no static attributes."""
        if not run.run_inputs:
            return outcomes
        return [
            StepOutcome(
                name=outcome.name,
                context=seed_run_input_bag(outcome.context, run.run_inputs),
                summary=outcome.summary,
                failure=outcome.failure,
            )
            for outcome in outcomes
        ]

    @staticmethod
    def _store_step_outcomes(
        step_outcomes: dict[str, dict[str, WorkflowContext]],
        node_id: str,
        outcomes: list[StepOutcome],
    ) -> None:
        step_outcomes[node_id] = {outcome.name: outcome.context for outcome in outcomes}

    @staticmethod
    def _serialize_outcomes(outcomes: list[StepOutcome]) -> dict[str, Any]:
        persisted = {
            outcome.name: redact_secrets_in_data(outcome.context.model_dump(mode="json"))
            for outcome in outcomes
        }
        return {
            "outcomes": cap_persisted_output(
                persisted,
                value_max=settings.step_output_value_max_bytes,
                total_max=settings.step_output_max_bytes,
            )
        }

    def _topological_sort(
        self, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Executable-node-filtered topological order.

        Raises ``GraphCycleError`` (a ``ValueError``) if the graph contains a
        cycle — see ``services.execution.graph.topological_order``. Workflow
        definitions are also validated for cycles at save time
        (``WorkflowService``), but this is defense in depth: canvas data can
        change between save and run (e.g. direct DB edits, older saved
        workflows from before that validation existed).
        """
        return _gr.topological_sort(nodes, edges, self.plugin_registry)

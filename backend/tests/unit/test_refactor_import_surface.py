"""Import-surface + Hatchet-registration guard for the step_runner /
workflow_run package split (doc/refactoring/STEPRUNNER_WORKFLOWRUN.md §6.3).

Every public and test-private symbol that other modules / tests import from
``services.execution.step_runner`` and ``hatchet.workflows.workflow_run`` must
keep resolving from those exact paths after the files become packages. This
file fails loudly the moment a re-export is dropped.
"""

from __future__ import annotations

import importlib
from datetime import timedelta


def test_step_runner_public_symbols_importable() -> None:
    from services.execution.step_runner import (
        FanOutSignal,
        StepRunner,
        classify_step_exception,
    )

    assert FanOutSignal is not None
    assert callable(classify_step_exception)

    for name in (
        "_resolve_funnels",
        "_resolve_disabled_steps",
        "_blocked_by_upstream_failure",
        "_serialize_outcomes",
        "_seed_run_inputs",
        "_is_executable_node",
        "build_execution_plan",
        "load_execution_graph",
        "execute_all",
        "resume_after_join",
        "execute_subgraph",
    ):
        assert hasattr(StepRunner, name), name


def test_step_runner_guard_patch_targets_resolve() -> None:
    """test_step_runner_device_sessions.py patches these as string paths."""
    import services.execution.step_runner as m

    for name in (
        "pre_step_guard",
        "post_step_guard",
        "effective_produces",
        "capability_spec_from_plugin",
    ):
        assert hasattr(m, name), name


def test_workflow_run_public_symbols_importable() -> None:
    from hatchet.workflows import workflow_run as m

    for name in (
        "WorkflowRunInput",
        "prepare",
        "execute_steps",
        "build_workflow_execution",
        "workflow",
        "_run_steps_until_fan_out_or_done",
        "_aggregate_and_persist",
        "_dispatch_children",
        "child_workflow",
    ):
        assert hasattr(m, name), name


def test_child_workflow_object_identity_preserved() -> None:
    """test_wait_and_run_dispatch.py does
    ``patch.object(wf_run_module.child_workflow, "aio_run", ...)`` — the object
    exposed at the package root must be the one the dispatch code actually
    calls, i.e. the singleton from device_group_execution.
    """
    from hatchet.workflows import workflow_run as wf_run_module
    from hatchet.workflows.device_group_execution import child_workflow

    assert wf_run_module.child_workflow is child_workflow


def test_hatchet_registration_snapshot() -> None:
    from hatchet.workflows.workflow_run import workflow

    assert workflow.name == "WorkflowExecution"
    tasks = {t.name: t for t in workflow.tasks}
    # CF-01: the workflow-level on-failure task finalises runs the walk could not (DN-B).
    assert set(tasks) == {"prepare", "execute_steps", "fail_run-on-failure"}
    # SDK 2.x keeps these on private attributes; the public surface no longer exposes them.
    assert tasks["execute_steps"]._parents == [tasks["prepare"]]
    assert tasks["prepare"]._execution_timeout == timedelta(seconds=30)
    assert tasks["execute_steps"]._execution_timeout == timedelta(hours=24)
    # execute_steps holds live device sessions: SDK 2.x would evict it after a 15 minute wait.
    assert tasks["execute_steps"]._eviction_policy is None
    # A lost worker must fail the run, not replay the walk on another worker (HATCHET_UPDATE.md).
    assert tasks["execute_steps"]._max_reassignments_allowed == 0
    # prepare only claims the run (pending -> running) and is safe to reassign.
    assert tasks["prepare"]._max_reassignments_allowed is None


def test_run_dispatch_carries_an_engine_idempotency_key() -> None:
    """A second trigger for the same WorkflowRun id is rejected by the engine (HATCHET_UPDATE.md).

    The expression must return a string: ``input.run_id`` (an int) makes the engine create the run
    as FAILED. The TTL is only the safety cap of a status-based key, so it must outlive the 24 h
    task limit. Both the static and the per-published-workflow build carry it.
    """
    from hatchet_sdk import StatusBasedIdempotencyConfig

    from hatchet.workflows.workflow_run import build_workflow_execution, workflow

    for wf in (workflow, build_workflow_execution(name="WorkflowBackground-1")):
        config = wf._config.idempotency
        assert isinstance(config, StatusBasedIdempotencyConfig)
        assert config.key_expression == "string(input.run_id)"
        assert config.fallback_ttl > timedelta(hours=24)


def test_no_unguarded_event_entry_into_the_run_workflow() -> None:
    """``workflow:run`` was never pushed by the app; an event run bypasses the collision error."""
    from hatchet.workflows.workflow_run import workflow

    assert not workflow._config.on_events


def test_device_group_task_is_never_reassigned() -> None:
    from hatchet.workflows.device_group_execution import child_workflow

    (task,) = child_workflow.tasks
    assert task.name == "execute_device_group"
    assert task._max_reassignments_allowed == 0


def test_workers_import_cleanly() -> None:
    for mod in (
        "hatchet.worker",
        "hatchet.dynamic_worker",
        "hatchet.workflows.dispatch",
        "hatchet.workflows.scheduled_trigger",
    ):
        importlib.import_module(mod)

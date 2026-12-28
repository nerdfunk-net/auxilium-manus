"""Executor for the batfish-compare-snapshots step (Compare Batfish Snapshots).

Compares the run's snapshot (or a directly targeted one) with the snapshot before it or with the
network's baseline. Every device of the run gets ``attribute_bags[<output_key>]`` with
``changed``, ``summary``, ``snapshot`` and ``reference``, on both outcomes; a changed node the run
has no device for is added, so ``diff`` always names something (also with a git config source).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import service_factory
from core.models.runs import WorkflowRun
from models.workflow_context import DeviceContext, StepOutcome, WorkflowContext
from services.artifacts import ArtifactService
from services.batfish.baseline_service import BatfishBaselineService
from services.batfish.snapshot_diff import (
    CHECKS,
    SnapshotDiff,
    compare_snapshots,
    creation_times,
    previous_snapshot,
)
from workflow_steps.batfish_compare_snapshots.config import get_config
from workflow_steps.batfish_compare_snapshots.device_bags import devices_with_verdict
from workflow_steps.common.batfish_context import BatfishSnapshotRef, resolve_batfish_snapshot_ref
from workflow_steps.common.batfish_results import store_batfish_result
from workflow_steps.common.fact_entries import parse_output_key_config
from workflow_steps.common.run_logging import log_run_id
from workflow_steps.common.run_param_reference import resolve_config_reference
from workflow_steps.common.run_session import require_session

if TYPE_CHECKING:
    from services.network.netmiko.session_pool import DeviceSessionPool

logger = logging.getLogger(__name__)

_STEP_ID = "batfish-compare-snapshots"
_REFERENCES = ("previous", "baseline")
_NETWORK_SOURCES = ("", "fixed", "run_param")


def _parse_checks(raw: Any) -> list[str]:
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"{_STEP_ID}: checks must name at least one of {', '.join(CHECKS)}")
    unknown = [str(check) for check in raw if check not in CHECKS]
    if unknown:
        raise ValueError(f"{_STEP_ID}: unknown checks: {', '.join(unknown)}")
    return list(dict.fromkeys(raw))


def _verdict(diff: SnapshotDiff, *, snapshot: str, reference: str) -> tuple[bool, str]:
    """``(anything differs, one-line summary)``."""
    total = sum(diff.counts.values())
    summary = (
        f"{total} change(s), {len(diff.missing_devices)} device(s) missing, "
        f"{len(diff.added_devices)} added ({snapshot} vs {reference})"
    )
    return bool(total or diff.missing_devices or diff.added_devices), summary


def _source_id(context: WorkflowContext, config: dict[str, Any]) -> str:
    direct = str(config.get("batfish_source_id") or "").strip()
    stored = context.metadata.get("batfish")
    return direct or str((stored if isinstance(stored, dict) else {}).get("source_id") or "")


async def _resolve_reference(
    *,
    batfish: Any,
    snap: BatfishSnapshotRef,
    reference: str,
    context: WorkflowContext,
    config: dict[str, Any],
    run: WorkflowRun,
) -> str:
    entries = await batfish.list_snapshots_with_metadata(
        snap.connection, batfish_network=snap.network
    )
    if reference == "previous":
        name = previous_snapshot(entries, snap.snapshot)
        if not creation_times(entries).get(snap.snapshot):
            raise ValueError(
                f"{_STEP_ID}: snapshot {snap.snapshot!r} has no creation time, so the one "
                "before it cannot be told"
            )
        if name is None:
            raise ValueError(
                f"{_STEP_ID}: network {snap.network!r} has no earlier snapshot than "
                f"{snap.snapshot!r} to compare with"
            )
        return name
    source_id = _source_id(context, config)
    db = require_session(run, _STEP_ID)
    mark = BatfishBaselineService(db).get(source_id, snap.network) if source_id else None
    if mark is None:
        raise ValueError(
            f"{_STEP_ID}: network {snap.network!r} has no baseline; set one under "
            "Settings -> Sources -> Batfish -> Manage"
        )
    state = mark.state(entries)
    if state != "ok":
        reason = "does not exist any more" if state == "missing" else "was replaced by another one"
        raise ValueError(f"{_STEP_ID}: the baseline snapshot {mark.snapshot!r} {reason}")
    return mark.snapshot


def _with_network(config: dict[str, Any], run: WorkflowRun) -> dict[str, Any]:
    """``config`` with ``network`` taken from the run parameter when ``network_source`` says so."""
    network = resolve_config_reference(
        config,
        source_key="network_source",
        param_key="network_param",
        literal_key="network",
        run_inputs=run.run_inputs,
    )
    # Empty must not look like "no direct target": that would judge the run's own snapshot.
    if str(config.get("network_source") or "").strip() == "run_param" and not network:
        raise ValueError(f"{_STEP_ID}: run parameter {config.get('network_param')!r} is empty")
    return {**config, "network": network}


async def _resolve_snapshots(
    batfish: Any,
    *,
    reference: str,
    context: WorkflowContext,
    config: dict[str, Any],
    run: WorkflowRun,
) -> tuple[BatfishSnapshotRef, str]:
    """The snapshot to judge and the name of the one to compare it with."""
    config = _with_network(config, run)
    snap = await resolve_batfish_snapshot_ref(
        context=context, config=config, run=run, batfish=batfish, step_id=_STEP_ID
    )
    name = await _resolve_reference(
        batfish=batfish,
        snap=snap,
        reference=reference,
        context=context,
        config=config,
        run=run,
    )
    return snap, name


async def _marked_devices(
    batfish: Any,
    snap: BatfishSnapshotRef,
    context: WorkflowContext,
    diff: SnapshotDiff,
    *,
    bag_name: str,
    reference: str,
) -> dict[str, DeviceContext]:
    rows = await batfish.node_properties(
        snap.connection,
        batfish_network=snap.network,
        snapshot=snap.snapshot,
        properties="Configuration_Format",
    )
    return devices_with_verdict(
        context.devices,
        changes=diff.changes_by_node(),
        snapshot_nodes=[str(row["Node"]) for row in rows if row.get("Node")],
        bag_name=bag_name,
        snapshot=snap.snapshot,
        reference=reference,
    )


def _parse_config(config: dict[str, Any]) -> tuple[dict[str, Any], str, str, list[str]]:
    """``(merged config, output key, reference, checks)``; ``ValueError`` when unusable."""
    merged = {**get_config(), **config}
    output_key = parse_output_key_config(
        merged.get("output_key"), step_id=_STEP_ID, default="batfish_diff", key_name="output_key"
    )
    reference = str(merged.get("reference") or "").strip()
    if reference not in _REFERENCES:
        raise ValueError(f"{_STEP_ID}: reference must be one of {', '.join(_REFERENCES)}")
    if str(merged.get("network_source") or "").strip() not in _NETWORK_SOURCES:
        raise ValueError(f"{_STEP_ID}: network_source must be fixed or run_param")
    return merged, output_key, reference, _parse_checks(merged.get("checks"))


async def _diff_entry(
    artifact_service: ArtifactService,
    diff: SnapshotDiff,
    *,
    context: WorkflowContext,
    node_id: str,
    snapshot: str,
    reference_snapshot: str,
) -> dict[str, Any]:
    return await store_batfish_result(
        artifact_service,
        diff.rows,
        context=context,
        node_id=node_id,
        question="snapshot_diff",
        snapshot=snapshot,
        reference_snapshot=reference_snapshot,
        total_changes=sum(diff.counts.values()),
        counts=diff.counts,
        missing_devices=diff.missing_devices,
        added_devices=diff.added_devices,
    )


async def execute(
    *,
    config: dict[str, Any],
    context: WorkflowContext,
    run: WorkflowRun,
    artifact_service: ArtifactService,
    node_id: str,
    device_sessions: DeviceSessionPool,
) -> list[StepOutcome]:
    del device_sessions  # unused: Batfish is reached via pybatfish, not Netmiko

    merged_config, output_key, reference, checks = _parse_config(config)
    batfish = service_factory.get_batfish_app_service()
    snap, reference_name = await _resolve_snapshots(
        batfish, reference=reference, context=context, config=merged_config, run=run
    )
    diff = await compare_snapshots(
        batfish,
        snap.connection,
        batfish_network=snap.network,
        snapshot=snap.snapshot,
        reference_snapshot=reference_name,
        checks=checks,
    )
    changed, summary = _verdict(diff, snapshot=snap.snapshot, reference=reference_name)
    entry = await _diff_entry(
        artifact_service,
        diff,
        context=context,
        node_id=node_id,
        snapshot=snap.snapshot,
        reference_snapshot=reference_name,
    )
    devices = await _marked_devices(
        batfish, snap, context, diff, bag_name=output_key, reference=reference_name
    )
    metadata = {**context.metadata, f"{node_id}.{output_key}": entry}
    update = {"metadata": metadata, "devices": devices}

    logger.info("%s finished run_id=%s node_id=%s %s", _STEP_ID, log_run_id(run), node_id, summary)
    return [
        StepOutcome(
            name="diff" if changed else "no_diff",
            context=context.model_copy(update=update),
            summary=summary,
        )
    ]

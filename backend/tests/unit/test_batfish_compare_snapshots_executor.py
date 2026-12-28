"""Tests for batfish-compare-snapshots (Compare Batfish Snapshots)."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from models.workflow_context import DeviceContext, WorkflowContext
from services.artifacts import InMemoryArtifactService
from services.batfish.baseline_service import BaselineMark
from services.batfish.credentials import BatfishConnection
from workflow_steps.batfish_compare_snapshots.executor import execute
from workflow_steps.common.batfish_context import store_batfish_snapshot

pytestmark = pytest.mark.asyncio

_PKG = "workflow_steps.batfish_compare_snapshots.executor"
_SNAPSHOTS = [
    {"name": name, "metadata": {"creationTimestamp": f"2026-12-0{day}T00:00:00Z"}}
    for day, name in enumerate(["run-1", "run-2", "run-3"], start=1)
]


_DEVICE = DeviceContext(id="d", name="d", hostname="d")


def _context(snapshot: str = "run-3") -> WorkflowContext:
    return store_batfish_snapshot(
        WorkflowContext(run_id="uuid", workflow_id="7", devices={"d": _DEVICE}),
        connection=BatfishConnection(host="batfish", port=9996),
        network="net",
        snapshot=snapshot,
        source_id="lab",
    )


def _batfish(rows: dict[str, list[dict[str, Any]]] | None = None) -> MagicMock:
    batfish = MagicMock()
    batfish.list_snapshots_with_metadata = AsyncMock(return_value=_SNAPSHOTS)

    async def differential(connection, *, question, **kwargs):
        return (rows or {}).get(question, [])

    batfish.differential = AsyncMock(side_effect=differential)
    # The nodes of the compared snapshot.
    batfish.node_properties = AsyncMock(return_value=[{"Node": n} for n in ("d", "r1", "r2")])
    return batfish


def _mark(baseline: str | tuple[str, str] | None) -> BaselineMark | None:
    if baseline is None:
        return None
    return BaselineMark(*baseline) if isinstance(baseline, tuple) else BaselineMark(baseline)


async def _run(
    batfish: MagicMock,
    config: dict[str, Any] | None = None,
    *,
    context: WorkflowContext | None = None,
    baseline: str | tuple[str, str] | None = None,
    run_inputs: dict[str, Any] | None = None,
):
    with (
        patch(f"{_PKG}.service_factory") as factory,
        patch(f"{_PKG}.require_session"),
        patch(f"{_PKG}.BatfishBaselineService") as baselines,
    ):
        factory.get_batfish_app_service.return_value = batfish
        baselines.return_value.get.return_value = (
            BaselineMark(*baseline)
            if isinstance(baseline, tuple)
            else baseline and BaselineMark(baseline)
        )
        return await execute(
            config=config or {},
            context=context or _context(),
            run=MagicMock(id=3, run_inputs=run_inputs),
            artifact_service=InMemoryArtifactService(),
            node_id="n1",
            device_sessions=MagicMock(),
        )


def _asked(batfish: MagicMock) -> set[str]:
    return {call.kwargs["question"] for call in batfish.differential.call_args_list}


def _bag(outcome, device_id: str, key: str = "batfish_diff") -> dict[str, Any]:
    return outcome.context.devices[device_id].attribute_bags[key]


def _with_devices(*devices: DeviceContext) -> WorkflowContext:
    return _context().model_copy(update={"devices": {d.id: d for d in devices}})


async def test_identical_snapshots_take_no_diff_and_keep_the_devices() -> None:
    batfish = _batfish()
    [outcome] = await _run(batfish)
    assert outcome.name == "no_diff"
    assert list(outcome.context.devices) == ["d"]
    assert outcome.context.metadata["n1.batfish_diff"]["total_changes"] == 0
    assert _bag(outcome, "d") == {
        "changed": False,
        "summary": "no changes",
        "snapshot": "run-3",
        "reference": "run-2",
    }


async def test_previous_is_the_snapshot_created_just_before_the_current_one() -> None:
    batfish = _batfish()
    await _run(batfish)
    call = batfish.differential.call_args_list[0].kwargs
    assert (call["snapshot"], call["reference_snapshot"]) == ("run-3", "run-2")


async def test_baseline_reference_uses_the_marked_snapshot() -> None:
    batfish = _batfish()
    await _run(batfish, {"reference": "baseline"}, baseline="run-1")
    assert batfish.differential.call_args.kwargs["reference_snapshot"] == "run-1"


@pytest.mark.parametrize(
    ("config", "kwargs", "message"),
    [
        ({"reference": "baseline"}, {}, "no baseline"),
        ({"reference": "baseline"}, {"baseline": "gone"}, "does not exist"),
        ({"reference": "baseline"}, {"baseline": ("run-1", "older")}, "replaced"),
        ({}, {"context": _context("unlisted")}, "no creation time"),
        ({}, {"context": _context("run-1")}, "no earlier snapshot"),
        ({"reference": "yesterday"}, {}, "reference"),
        ({"checks": []}, {}, "checks"),
        ({"checks": ["routes", "vlan"]}, {}, "vlan"),
    ],
)
async def test_unusable_config_or_reference_fails(config, kwargs, message) -> None:
    with pytest.raises(ValueError, match=message):
        await _run(_batfish(), config, **kwargs)


async def test_only_the_selected_checks_are_asked() -> None:
    batfish = _batfish()
    await _run(batfish, {"checks": ["acl"]})
    assert _asked(batfish) == {"nodeProperties", "compareFilters", "namedStructures"}


async def test_a_change_marks_the_runs_own_devices_and_keeps_their_data() -> None:
    changed = DeviceContext(
        id="uuid-1",
        name="R1.example.org",
        hostname="R1.example.org",
        attribute_bags={"nautobot": {"role": "core"}},
    )
    same = DeviceContext(id="uuid-2", name="r2", hostname="r2")
    batfish = _batfish({"routes": [{"Node": "r1", "Network": "192.168.9.0/24"}]})
    [outcome] = await _run(batfish, context=_with_devices(changed, same))
    assert outcome.name == "diff"
    assert sorted(outcome.context.devices) == ["uuid-1", "uuid-2"]
    assert outcome.context.devices["uuid-1"].attribute_bags["nautobot"] == {"role": "core"}
    assert _bag(outcome, "uuid-1")["changed"] is True
    assert _bag(outcome, "uuid-1")["summary"] == "routes: 1"
    assert _bag(outcome, "uuid-2")["changed"] is False


async def test_a_changed_node_without_a_run_device_is_added() -> None:
    batfish = _batfish(
        {
            "routes": [{"Node": "r2"}],
            "interfaceProperties": [{"Interface": {"hostname": "r1", "interface": "Lo0"}}],
        }
    )
    [outcome] = await _run(batfish)
    assert sorted(outcome.context.devices) == ["d", "r1", "r2"]
    assert _bag(outcome, "r2")["summary"] == "routes: 1"
    entry = outcome.context.metadata["n1.batfish_diff"]
    assert entry["total_changes"] == 2
    assert entry["counts"]["routes"] == 1 and entry["counts"]["interfaces"] == 1


async def test_a_missing_device_is_reported_apart_from_real_changes() -> None:
    batfish = _batfish(
        {
            "nodeProperties": [{"Node": "r3", "KeyPresence": "Only in Reference"}],
            "interfaceProperties": [{"Interface": {"hostname": "r3", "interface": "Lo0"}}],
        }
    )
    [outcome] = await _run(batfish)
    assert outcome.name == "diff"
    assert _bag(outcome, "r3")["summary"] == "device missing"
    assert _bag(outcome, "r3")["changed"] is True
    entry = outcome.context.metadata["n1.batfish_diff"]
    assert entry["missing_devices"] == ["r3"]
    assert entry["total_changes"] == 0


async def test_a_device_batfish_does_not_know_is_not_reported_as_unchanged() -> None:
    other = DeviceContext(id="x", name="unknown", hostname="unknown")
    [outcome] = await _run(_batfish(), context=_with_devices(other))
    assert _bag(outcome, "x")["changed"] is None
    assert _bag(outcome, "x")["summary"] == "not in snapshot"


async def test_output_key_names_the_bag() -> None:
    [outcome] = await _run(_batfish(), {"output_key": "drift"})
    assert _bag(outcome, "d", "drift")["changed"] is False


async def test_a_short_inventory_name_matches_an_fqdn_node() -> None:
    batfish = _batfish({"routes": [{"Node": "r1.example.org"}]})
    batfish.node_properties.return_value = [{"Node": "r1.example.org"}]
    device = DeviceContext(id="x", name="r1", hostname="r1")
    [outcome] = await _run(batfish, context=_with_devices(device))
    assert list(outcome.context.devices) == ["x"]
    assert _bag(outcome, "x")["changed"] is True


async def test_an_ambiguous_short_name_matches_nothing() -> None:
    batfish = _batfish()
    batfish.node_properties.return_value = [{"Node": "r1.a.org"}, {"Node": "r1.b.org"}]
    device = DeviceContext(id="x", name="r1", hostname="r1")
    [outcome] = await _run(batfish, context=_with_devices(device))
    assert _bag(outcome, "x")["changed"] is None


async def test_an_added_node_never_overwrites_a_run_device_of_the_same_id() -> None:
    device = DeviceContext(id="r2", name="other", hostname="other")
    batfish = _batfish({"routes": [{"Node": "r2"}]})
    batfish.node_properties.return_value = [{"Node": "r2"}]
    [outcome] = await _run(batfish, context=_with_devices(device))
    assert outcome.context.devices["r2"].name == "other"
    assert outcome.context.devices["batfish-r2"].attribute_bags["batfish_diff"]["changed"] is True


_PARAM_CONFIG = {
    "batfish_source_id": "lab",
    "network_source": "run_param",
    "network_param": "network_name",
}
_REFS = "workflow_steps.common.batfish_context"


async def _run_direct(batfish: MagicMock, config: dict[str, Any], run_inputs: dict[str, Any]):
    with (
        patch(f"{_REFS}.require_session"),
        patch(f"{_REFS}.resolve_batfish_connection"),
        patch(f"{_REFS}.assert_batfish_network_exists", new=AsyncMock()),
        patch(f"{_REFS}.resolve_latest_snapshot_name", new=AsyncMock(return_value="run-3")),
    ):
        return await _run(batfish, config, run_inputs=run_inputs)


async def test_network_comes_from_the_run_parameter_not_from_the_typed_value() -> None:
    batfish = _batfish()
    await _run_direct(
        batfish, {**_PARAM_CONFIG, "network": "stale"}, {"network_name": " production "}
    )
    assert batfish.differential.call_args.kwargs["batfish_network"] == "production"


async def test_fixed_network_source_ignores_run_inputs() -> None:
    batfish = _batfish()
    config = {"batfish_source_id": "lab", "network": "typed", "network_source": "fixed"}
    await _run_direct(batfish, config, {"network_name": "other"})
    assert batfish.differential.call_args.kwargs["batfish_network"] == "typed"


@pytest.mark.parametrize(
    ("config", "run_inputs", "message"),
    [
        (_PARAM_CONFIG, {}, "not present"),
        (_PARAM_CONFIG, {"network_name": "  "}, "is empty"),
        ({**_PARAM_CONFIG, "network_param": ""}, {}, "network_param is not set"),
        ({**_PARAM_CONFIG, "batfish_source_id": ""}, {"network_name": "p"}, "both"),
    ],
)
async def test_unusable_network_run_parameter_fails(config, run_inputs, message) -> None:
    batfish = _batfish()
    with pytest.raises(ValueError, match=message):
        await _run_direct(batfish, config, run_inputs)
    batfish.differential.assert_not_called()


async def test_a_network_named_by_the_run_parameter_must_exist() -> None:
    batfish = _batfish()
    refuse = AsyncMock(side_effect=ValueError("network 'typo' does not exist"))
    with (
        patch(f"{_REFS}.require_session"),
        patch(f"{_REFS}.resolve_batfish_connection"),
        patch(f"{_REFS}.assert_batfish_network_exists", new=refuse),
        pytest.raises(ValueError, match="does not exist"),
    ):
        await _run(batfish, _PARAM_CONFIG, run_inputs={"network_name": "typo"})
    assert refuse.call_args.args[2] == "typo"
    batfish.differential.assert_not_called()


async def test_unknown_network_source_is_refused() -> None:
    with pytest.raises(ValueError, match="network_source"):
        await _run(_batfish(), {"network_source": "RUN_PARAM"})

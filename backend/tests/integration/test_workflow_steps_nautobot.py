"""Area 4 — Nautobot-backed workflow steps (plan §7.2).

Direct executor calls. The ``run`` is attached to a live session that also
holds the seeded ``sources.nautobot.itest`` setting, so the executors'
``object_session(run)`` → ``resolve_nautobot_credentials`` path is exercised
end to end.
"""

from __future__ import annotations

import uuid

import pytest

import core.database as db_mod
from models.workflow_context import DeviceContext, DeviceStatus, WorkflowContext
from services.artifacts import InMemoryArtifactService
from tests.integration.helpers.aio import run as arun
from tests.integration.helpers.workflows import build_linear_workflow, make_run, node
from workflow_steps.get_nautobot_attributes.executor import execute as get_nautobot_attributes
from workflow_steps.get_nautobot_devices.executor import execute as get_nautobot_devices

LAB_NAMES = frozenset({"LAB.local.zz", "lab-2.local.zz", "switch.lab.zz"})

pytestmark = [
    pytest.mark.integration,
    pytest.mark.usefixtures("require_nautobot", "require_postgres", "clean_tables"),
]


@pytest.fixture
def session():
    s = db_mod.SessionLocal()
    try:
        yield s
    finally:
        s.close()


@pytest.fixture
def run(session, admin_user, nautobot_source, nautobot_app):
    wf = build_linear_workflow(
        session,
        creator_id=admin_user.id,
        nodes=[node("n1", "get-nautobot-devices", {})],
    )
    return make_run(session, workflow=wf, triggered_by_id=admin_user.id)


def _ctx(run) -> WorkflowContext:
    return WorkflowContext(run_id=run.uuid, workflow_id=str(run.workflow_id))


def _filter(field: str, value: str, *, operator: str = "equals") -> dict:
    return {
        "logic": "AND",
        "negate": False,
        "id": "root",
        "items": [{"field": field, "operator": operator, "value": value}],
    }


def _call(executor, run, config, ctx=None, node_id="n1"):
    async def _body():
        return await executor(
            config=config,
            context=ctx or _ctx(run),
            run=run,
            artifact_service=InMemoryArtifactService(),
            node_id=node_id,
            device_sessions=None,
        )

    return arun(_body())


# --------------------------------------------------------------------------- #
def test_get_nautobot_devices_filter(run) -> None:
    outcomes = _call(
        get_nautobot_devices,
        run,
        {
            "nautobot_source_id": "itest",
            "inventory_type": "filter",
            "device_filter": _filter("tag", "lab"),
        },
    )
    ctx = next(o for o in outcomes if o.name == "success").context
    assert {d.name for d in ctx.devices.values()} >= LAB_NAMES
    assert all(d.source_id == "itest" for d in ctx.devices.values())


def test_get_nautobot_devices_filter_without_match_is_empty_success(run) -> None:
    outcomes = _call(
        get_nautobot_devices,
        run,
        {
            "nautobot_source_id": "itest",
            "inventory_type": "filter",
            "device_filter": _filter("status", "Offline"),
        },
    )
    ctx = next(o for o in outcomes if o.name == "success").context
    assert ctx.devices == {}
    assert ctx.metadata["n1.total"] == 0


def _lab_context(run) -> WorkflowContext:
    outcomes = _call(
        get_nautobot_devices,
        run,
        {
            "nautobot_source_id": "itest",
            "inventory_type": "filter",
            "device_filter": _filter("tag", "lab"),
        },
    )
    ctx = next(o for o in outcomes if o.name == "success").context
    lab = {i: d for i, d in ctx.devices.items() if d.name in LAB_NAMES}
    assert len(lab) == len(LAB_NAMES), "the three lab devices must be in Nautobot"
    return ctx.model_copy(update={"devices": lab})


def test_get_nautobot_devices_static(run) -> None:
    ids = list(_lab_context(run).devices)

    outcomes = _call(
        get_nautobot_devices,
        run,
        {"nautobot_source_id": "itest", "inventory_type": "static", "device_ids": ids},
    )
    ctx = next(o for o in outcomes if o.name == "success").context
    assert sorted(ctx.devices) == sorted(ids)


def test_get_nautobot_attributes(run) -> None:
    ctx = _lab_context(run)

    # list_of_attributes is a list of attribute-GROUP keys (see
    # attribute_bag.ATTR_TO_VAR), not individual custom-field names.
    outcomes = _call(
        get_nautobot_attributes,
        run,
        {"nautobot_source_id": "itest", "list_of_attributes": ["custom_fields"]},
        ctx=ctx,
        node_id="a1",
    )
    enriched = next(o for o in outcomes if o.name == "success").context
    assert len(enriched.devices) == len(ctx.devices)
    for device in enriched.devices.values():
        assert device.attribute_bags["nautobot"]["custom_fields"]["net"] == "lab"


def test_get_nautobot_attributes_routes_only_the_missing_device_to_failure(run) -> None:
    """One device is not in Nautobot: it alone leaves through ``failure``."""
    lab = _lab_context(run)
    ghost = DeviceContext(
        id=str(uuid.uuid4()),
        name="itest-not-in-nautobot",
        hostname="itest-not-in-nautobot",
        source_id="itest",
    )
    ctx = lab.model_copy(update={"devices": {**lab.devices, ghost.id: ghost}})

    outcomes = _call(
        get_nautobot_attributes,
        run,
        {"nautobot_source_id": "itest", "list_of_attributes": ["custom_fields"]},
        ctx=ctx,
        node_id="a1",
    )

    by_name = {o.name: o.context for o in outcomes}
    assert set(by_name["success"].devices) == set(lab.devices)
    assert set(by_name["failure"].devices) == {ghost.id}
    failed = by_name["failure"].devices[ghost.id]
    assert failed.status is DeviceStatus.FAILED
    assert failed.errors, "the failed device carries its DeviceError"
    assert failed.errors[0].code == "not_found"


def test_get_nautobot_attributes_all_devices_missing_leaves_success_empty(run) -> None:
    ghost = DeviceContext(id=str(uuid.uuid4()), name="itest-ghost", hostname="itest-ghost")
    ctx = _ctx(run).model_copy(update={"devices": {ghost.id: ghost}})

    outcomes = _call(
        get_nautobot_attributes,
        run,
        {"nautobot_source_id": "itest", "list_of_attributes": ["custom_fields"]},
        ctx=ctx,
        node_id="a1",
    )

    by_name = {o.name: o.context for o in outcomes}
    assert by_name.get("success") is None or not by_name["success"].devices
    assert set(by_name["failure"].devices) == {ghost.id}


@pytest.mark.parametrize(
    "config",
    [
        {"nautobot_source_id": ""},
        {"nautobot_source_id": "no-such-source"},
    ],
)
def test_misconfig_raises_value_error(run, config) -> None:
    config = {"inventory_type": "filter", "device_filter": _filter("status", "Active"), **config}
    with pytest.raises(ValueError):
        _call(get_nautobot_devices, run, config)

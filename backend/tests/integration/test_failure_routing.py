"""One device fails: only that device leaves through ``failure`` (plan F1, F3, F4, F8).

Linear workflows through ``StepRunner.execute_all`` against the lab devices. A fault device
(``helpers/faults.py``) is added to a ``get-from-list`` step next to healthy lab devices.
Fan-out and Hatchet are not involved here; that is the L2 layer.

Needs three healthy lab devices: ``LAB_DEVICE_HOSTS=<ip>,<ip>,<ip>`` in ``backend/.env.test``
(the tests skip otherwise).
"""

from __future__ import annotations

import pytest

import core.database as db_mod
from core.config import settings
from repositories.run_repository import RunRepository
from services.execution.step_runner import StepRunner
from tests.integration.helpers import faults
from tests.integration.helpers.aio import run as arun
from tests.integration.helpers.workflows import build_linear_workflow, edge, make_run, node

pytestmark = [
    pytest.mark.integration,
    pytest.mark.usefixtures("require_postgres", "require_cisco_device", "clean_tables"),
]


@pytest.fixture
def session():
    s = db_mod.SessionLocal()
    try:
        yield s
    finally:
        s.close()


@pytest.fixture(autouse=True)
def _artifacts_under_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_directory", tmp_path)


def _cmd(credential: str, **extra) -> dict:
    return node(
        "cmd",
        "run-command",
        {"credential_reference": credential, "commands": ["show clock"], "parser": "none", **extra},
    )


def _marker(node_id: str) -> dict:
    """A step that only records which devices reached it (nothing is sent to a device)."""
    return node(
        node_id,
        "update-attribute",
        {
            "attributes": [
                {"mode": "fixed", "destination_path": "device.hostname", "fixed_value": "seen"}
            ]
        },
    )


def _execute(session, admin_user, nodes, edges):
    wf = build_linear_workflow(session, creator_id=admin_user.id, nodes=nodes, edges=edges)
    run = make_run(session, workflow=wf, triggered_by_id=admin_user.id)

    async def _body():
        runner = StepRunner(session)
        try:
            return await runner.execute_all(run=run, workflow=wf)
        finally:
            await runner.close_device_sessions()

    arun(_body())
    return {r.step_node_id: r for r in RunRepository(session).get_step_results_for_run(run.id)}


def _names(result, handle: str) -> set[str]:
    """Device names that left the step through ``handle``."""
    outcome = (result.output or {}).get("outcomes", {}).get(handle) or {}
    return {d["name"] for d in outcome.get("devices", {}).values()}


def _errors(result, handle: str) -> dict[str, list[dict]]:
    outcome = (result.output or {}).get("outcomes", {}).get(handle) or {}
    return {d["name"]: d["errors"] for d in outcome.get("devices", {}).values()}


def test_f1_only_the_unreachable_device_leaves_through_failure(
    session, admin_user, ssh_credential
) -> None:
    healthy = faults.healthy_devices(3)
    bad = faults.unreachable_device()
    results = _execute(
        session,
        admin_user,
        [
            node("list", "get-from-list", faults.list_config(*healthy, bad)),
            _cmd(ssh_credential),
        ],
        [edge("list", "cmd")],
    )

    cmd = results["cmd"]
    assert cmd.status == "partial"
    assert _names(cmd, "success") == {d.name for d in healthy}
    assert _names(cmd, "failure") == {bad.name}

    (error,) = _errors(cmd, "failure")[bad.name]
    assert error["failure"]["phase"] == "connect"
    assert error["failure"]["kind"] in faults.UNREACHABLE_KINDS


def test_f4_each_handle_feeds_only_its_own_devices(session, admin_user, ssh_credential) -> None:
    healthy = faults.healthy_devices(3)
    bad = faults.unreachable_device()
    results = _execute(
        session,
        admin_user,
        [
            node("list", "get-from-list", faults.list_config(*healthy, bad)),
            _cmd(ssh_credential),
            _marker("on_success"),
            _marker("on_failure"),
        ],
        [
            edge("list", "cmd"),
            edge("cmd", "on_success", source_handle="success"),
            edge("cmd", "on_failure", source_handle="failure"),
        ],
    )

    assert _names(results["on_success"], "success") == {d.name for d in healthy}
    assert _names(results["on_failure"], "success") == {bad.name}


def test_f3_every_device_fails_and_the_next_step_is_skipped(
    session, admin_user, ssh_credential
) -> None:
    bad = (faults.unreachable_device("itest-bad-1"), faults.refused_device("itest-bad-2"))
    results = _execute(
        session,
        admin_user,
        [
            node("list", "get-from-list", faults.list_config(*bad)),
            _cmd(ssh_credential),
            _marker("after"),
        ],
        [edge("list", "cmd"), edge("cmd", "after")],
    )

    assert results["cmd"].status == "failed"
    assert _names(results["cmd"], "failure") == {d.name for d in bad}
    assert _names(results["cmd"], "success") == set()
    assert results["after"].status == "skipped"


def test_f8_a_configuration_error_stops_the_step_instead_of_routing_devices(
    session, admin_user, ssh_credential
) -> None:
    healthy = faults.healthy_devices(1)
    results = _execute(
        session,
        admin_user,
        [
            node("list", "get-from-list", faults.list_config(*healthy)),
            _cmd(ssh_credential, parser="no-such-parser"),
            _marker("on_success"),
            _marker("on_failure"),
        ],
        [
            edge("list", "cmd"),
            edge("cmd", "on_success", source_handle="success"),
            edge("cmd", "on_failure", source_handle="failure"),
        ],
    )

    assert results["cmd"].status == "failed"
    assert results["on_success"].status == "skipped"
    assert results["on_failure"].status == "skipped"

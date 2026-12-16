"""A real config push through a change request: from-change-request, upload-config, merge-config.

The stage run renders ``snmp-server contact itest-change-<device>`` for the three lab devices and
opens a change request. Approving it starts a deploy workflow that reads the reviewed file back
(``from-change-request``), uploads it to ``unix:`` (``upload-config``) and
merges it into the running configuration (``merge-config``).

Every device had ``snmp-server contact`` set before the test, and none had SCP enabled, which
``upload-config`` needs. The test records both lines first and puts them back in ``finally``
(running configuration only, nothing is saved to startup), and it deletes the uploaded file. The
state after the test is asserted to equal the state before it.

The checksum check of ``upload-config`` (``verify_content``) is off in the passing case and pinned
as IT-06 in the other.
"""

from __future__ import annotations

import uuid

import pytest

from tests.integration.helpers import devices as lab
from tests.integration.helpers import faults
from tests.integration.helpers.api import API, wait_for_run
from tests.integration.helpers.change_requests import staged_change_request
from tests.integration.helpers.workflows import edge, node

pytestmark = [
    pytest.mark.integration,
    pytest.mark.hatchet,
    pytest.mark.mutations,
    pytest.mark.usefixtures(
        "require_postgres", "require_cisco_device", "require_gitea", "clean_tables"
    ),
]

PREFIX = "snmp-server contact"
# The lab devices (IOS-XE on Linux) have no flash: their file system is unix:.
FILE_SYSTEM = "unix:"
# upload-config needs SCP on the device; the test switches it on and restores it.
SCP = "ip scp server enable"


def _push_workflow(credential: str, filename: str, verify_content: bool):
    def build(_marker: str):
        nodes = [
            node("from_cr", "from-change-request", {"load_configs": True}),
            node(
                "upload",
                "upload-config",
                {
                    "credential_reference": credential,
                    "content_source": "running_config",
                    "destination_filename": filename,
                    "file_system": FILE_SYSTEM,
                    "overwrite": True,
                    "verify_content": verify_content,
                },
            ),
            node(
                "merge",
                "merge-config",
                {"credential_reference": credential, "source_filename": f"{FILE_SYSTEM}{filename}"},
            ),
        ]
        return nodes, [edge("from_cr", "upload"), edge("upload", "merge")]

    return build


def _device_errors(step_result: dict) -> list[tuple]:
    """(device, code, kind, exception type) of every device error a step recorded."""
    outcomes = (step_result.get("output") or {}).get("outcomes") or {}
    found = []
    for outcome in outcomes.values():
        for device in (outcome.get("devices") or {}).values():
            for error in device.get("errors") or []:
                failure = error.get("failure") or {}
                found.append(
                    (
                        device["name"],
                        error.get("code"),
                        failure.get("kind"),
                        failure.get("exception_type"),
                    )
                )
    return found


@pytest.mark.parametrize(
    "verify_content",
    [
        False,
        pytest.param(
            True,
            marks=pytest.mark.xfail(
                strict=True,
                reason="IT-06: upload-config assumes the device appends one newline to the file "
                "(true on classic IOS); the lab's IOS-XE on Linux images store the bytes as sent, "
                "so the checksum check reports a mismatch for a correct upload",
            ),
        ),
    ],
    ids=["no-verify", "verify-content"],
)
def test_an_approved_change_request_configures_the_devices_and_the_test_restores_them(
    api_client, session_db, git_repository, ssh_credential, verify_content
) -> None:
    devices = faults.healthy_devices(3)
    before = lab.snapshot(PREFIX)
    scp_before = lab.snapshot(SCP)
    assert all(before[d.ip_address] for d in devices), (
        "every lab device has a contact line to restore"
    )
    filename = f"itest-cr-{uuid.uuid4().hex[:8]}.cfg"
    after_push: dict[str, str] = {}
    file_present: dict[str, bool] = {}

    try:
        for device in devices:
            lab.apply_line(device.ip_address, SCP)
        with staged_change_request(
            api_client,
            session_db,
            git_repository,
            ("", "", ""),
            devices,
            deploy_factory=_push_workflow(ssh_credential, filename, verify_content),
        ) as staged:
            approved = api_client.post(
                f"{API}/change-requests/{staged.id}/approve", headers=staged.headers
            )
            assert approved.status_code == 200, approved.text
            deploy_run = wait_for_run(
                api_client, approved.json()["deploy_run_id"], staged.headers, timeout=240
            )
            after_push = lab.snapshot(PREFIX)
            file_present = {
                d.ip_address: lab.file_exists(d.ip_address, f"{FILE_SYSTEM}{filename}")
                for d in devices
            }
            final = api_client.get(
                f"{API}/change-requests/{staged.id}", headers=staged.headers
            ).json()
    finally:
        for device in devices:
            lab.restore_line(device.ip_address, PREFIX, before[device.ip_address])
            lab.restore_line(device.ip_address, SCP, scp_before[device.ip_address])
            lab.delete_file(device.ip_address, f"{FILE_SYSTEM}{filename}")

    assert deploy_run["status"] == "success", [
        (r["step_node_id"], r["status"], _device_errors(r)) for r in deploy_run["step_results"]
    ]
    assert {s["step_node_id"]: s["status"] for s in deploy_run["step_results"]} == {
        "from_cr": "success",
        "upload": "success",
        "merge": "success",
    }
    assert final["status"] == "deployed"
    for device in devices:
        assert after_push[device.ip_address] == f"{PREFIX} itest-change-{device.name}"
        assert file_present[device.ip_address], "upload-config left the file on the device"

    assert lab.snapshot(PREFIX) == before, "the devices hold their old contact line again"
    assert lab.snapshot(SCP) == scp_before, "SCP is back to what it was"
    assert not any(lab.file_exists(d.ip_address, f"{FILE_SYSTEM}{filename}") for d in devices)

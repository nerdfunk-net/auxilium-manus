"""configure-replace-config: the device's reply to each command is kept as command output.

Like Run Command, the step records one ``CommandResult`` per command in
``device.command_results[node_id]`` (the run viewer's "Show command output"), with the reply in
an artifact. The rows are on the device on success and on every failure after the job ran.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from models.workflow_context import DeviceContext, WorkflowContext
from services.artifacts import InMemoryArtifactService
from services.pyats.common.exceptions import PyATSAPIError
from tests.unit.test_configure_replace_config_executor import (
    _BASE_CONFIG,
    _CONFIRM_COMMAND,
    _DEVICE_ID,
    _DIFF_COMMAND,
    _NODE_ID,
    _REPLACE_COMMAND,
    _device_with_testbed,
    _execute_response,
    _replace_confirm_response,
)
from workflow_steps.configure_replace_config.executor import execute

_MOD = "workflow_steps.configure_replace_config.executor"
_REPLACE_REPLY = "Total number of passes: 1\nRollback Done"
_CONFIRM_REPLY = "Confirm the configuration change"

pytestmark = pytest.mark.asyncio


async def _run(
    run_job_side_effect: list[Any], *, config: dict[str, Any] | None = None
) -> tuple[DeviceContext, str, InMemoryArtifactService]:
    """Run the step on one device; return the device, the outcome name and the artifacts."""
    artifacts = InMemoryArtifactService()
    with (
        patch("workflow_steps.common.run_session.object_session", return_value=MagicMock()),
        patch("workflow_steps.common.pyats_batch.PyATSSourceConfigService") as config_service,
        patch(f"{_MOD}.service_factory") as service_factory,
    ):
        config_service.return_value.resolve_credentials.return_value = MagicMock()
        shim = MagicMock()
        shim.run_job = AsyncMock(side_effect=run_job_side_effect)
        service_factory.get_pyats_app_service.return_value = shim
        outcomes = await execute(
            config=config or _BASE_CONFIG,
            context=WorkflowContext(
                run_id="run-1", workflow_id="wf-1", devices={_DEVICE_ID: _device_with_testbed()}
            ),
            run=MagicMock(id=1),
            artifact_service=artifacts,
            node_id=_NODE_ID,
            device_sessions=MagicMock(),
        )
    outcome = next(o for o in outcomes if _DEVICE_ID in o.context.devices)
    return outcome.context.devices[_DEVICE_ID], outcome.name, artifacts


async def test_success_records_both_replies_in_order() -> None:
    device, name, artifacts = await _run(
        [_replace_confirm_response(replace_raw=_REPLACE_REPLY, confirm_raw=_CONFIRM_REPLY)]
    )

    assert name == "success"
    rows = device.command_results[_NODE_ID]
    assert [row.command for row in rows] == [_REPLACE_COMMAND, _CONFIRM_COMMAND]
    assert all(row.success for row in rows)
    assert all(row.node_id == _NODE_ID for row in rows)
    assert rows[0].output_ref is not None and rows[1].output_ref is not None
    assert await artifacts.resolve(rows[0].output_ref) == _REPLACE_REPLY
    assert await artifacts.resolve(rows[1].output_ref) == _CONFIRM_REPLY
    assert rows[0].output_ref.kind == "command_output"


async def test_an_empty_reply_is_a_row_without_an_artifact() -> None:
    device, *_ = await _run(
        [_replace_confirm_response(replace_raw="", confirm_raw=None)]
    )

    rows = device.command_results[_NODE_ID]
    assert [row.command for row in rows] == [_REPLACE_COMMAND, _CONFIRM_COMMAND]
    assert all(row.success for row in rows)
    assert all(row.output_ref is None for row in rows)


async def test_replace_error_is_kept_as_a_failed_row() -> None:
    device, name, artifacts = await _run(
        [
            _replace_confirm_response(
                replace_raw=None,
                replace_error="Invalid config file bootflash:new_config.txt",
                include_confirm=False,
            )
        ]
    )

    assert name == "failure"
    assert device.errors[0].code == "replace_failed"
    (row,) = device.command_results[_NODE_ID]
    assert row.command == _REPLACE_COMMAND
    assert row.success is False
    assert row.output_ref is not None
    assert "Invalid config file" in await artifacts.resolve(row.output_ref)


async def test_confirm_error_keeps_the_replace_reply_and_the_failed_confirm() -> None:
    device, name, *_ = await _run(
        [_replace_confirm_response(replace_raw=_REPLACE_REPLY, confirm_error="timeout")]
    )

    assert name == "failure"
    assert device.errors[0].code == "confirm_failed"
    replace_row, confirm_row = device.command_results[_NODE_ID]
    assert replace_row.success is True
    assert confirm_row.success is False


async def test_no_pending_rollback_marks_the_confirm_row_failed() -> None:
    device, name, artifacts = await _run(
        [
            _replace_confirm_response(
                replace_raw=_REPLACE_REPLY,
                confirm_raw="%No Rollback Confirmed Change pending",
            )
        ]
    )

    assert name == "failure"
    assert device.errors[0].code == "confirm_not_pending"
    replace_row, confirm_row = device.command_results[_NODE_ID]
    assert replace_row.success is True
    assert confirm_row.success is False
    assert confirm_row.output_ref is not None
    assert "No Rollback Confirmed Change" in await artifacts.resolve(confirm_row.output_ref)


async def test_a_lost_job_has_no_command_output() -> None:
    device, name, *_ = await _run([PyATSAPIError("connection timed out")])

    assert name == "failure"
    assert _NODE_ID not in device.command_results


async def test_post_diff_mismatch_keeps_the_replace_rows() -> None:
    device, name, *_ = await _run(
        [
            _replace_confirm_response(replace_raw=_REPLACE_REPLY, confirm_raw=_CONFIRM_REPLY),
            _execute_response(_DIFF_COMMAND, raw="-no shutdown\n+shutdown"),
        ],
        config={**_BASE_CONFIG, "verify_diff_after_replace": True},
    )

    assert name == "failure"
    assert device.errors[0].code == "diff_mismatch"
    assert [row.command for row in device.command_results[_NODE_ID]] == [
        _REPLACE_COMMAND,
        _CONFIRM_COMMAND,
    ]
    assert "configure_replace_diff" in device.parsed[_NODE_ID]


async def test_a_skipped_replace_has_no_command_output() -> None:
    device, name, *_ = await _run(
        [_execute_response(_DIFF_COMMAND, raw="!Contextual Config Diffs:\n!No changes were found")],
        config={**_BASE_CONFIG, "skip_if_no_pending_changes": True},
    )

    assert name == "success"
    assert _NODE_ID not in device.command_results

"""Tests for run-command executor."""

from __future__ import annotations

import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from models.failure import FailureInfo
from models.workflow_context import Capability, DeviceContext, DeviceStatus, WorkflowContext
from services.artifacts import InMemoryArtifactService
from services.network.netmiko.connection import CommandResult as NetmikoCommandResult
from services.network.netmiko.connection import DeployResult as NetmikoDeployResult
from services.pyats.common.exceptions import PyATSAPIError
from tests.unit._step_helpers import patch_ssh_credential
from workflow_steps.common.failure_records import INVALID_INPUT
from workflow_steps.run_command.executor import execute

# A shim error as the step must not store it raw: an escape, a bidi override, and 600 characters.
SHIM_ERROR = "Schema failed" + "\x1b" + "[31m " + "\u202e" + "  " + "x" * 600


def _device(device_id: str = "device-1") -> DeviceContext:
    return DeviceContext(
        id=device_id,
        name="router1",
        hostname="router1",
        primary_ip4="10.0.0.1/24",
        network_driver="cisco_ios",
        status=DeviceStatus.OK,
    )


class RunCommandExecutorTests(unittest.IsolatedAsyncioTestCase):
    async def test_stores_command_results(self) -> None:
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.send_commands = AsyncMock(
                return_value=NetmikoCommandResult(
                    success=True,
                    output="Cisco IOS",
                    command_outputs={"show version": "Cisco IOS"},
                )
            )

            context = WorkflowContext(
                run_id="run-uuid-1",
                workflow_id="wf-1",
                devices={"device-1": _device()},
            )

            outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                    "parser": "none",
                },
                context=context,
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        self.assertEqual(len(outcomes), 1)
        device = outcomes[0].context.devices["device-1"]
        self.assertIn("node-1", device.command_results)
        self.assertEqual(len(device.command_results["node-1"]), 1)
        self.assertEqual(device.command_results["node-1"][0].command, "show version")
        self.assertIsNotNone(device.command_results["node-1"][0].output_ref)

    async def test_textfsm_summary_uses_row_count(self) -> None:
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        parsed = [{"hostname": "r1"}, {"hostname": "r2"}]
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.send_commands = AsyncMock(
                return_value=NetmikoCommandResult(
                    success=True,
                    output=json.dumps(parsed),
                    command_outputs={"show ip route": json.dumps(parsed, indent=2)},
                    structured_commands=["show ip route"],
                )
            )

            outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show ip route"],
                    "parser": "textfsm",
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        device = outcomes[0].context.devices["device-1"]
        summary = device.command_results["node-1"][0].summary
        self.assertEqual(summary, "2 row(s) parsed")

        # Normalized inline shape: identical to what parser="genie" produces,
        # so downstream steps don't need to know which parser ran.
        self.assertEqual(
            device.parsed["parsed"]["show ip route"], {"parsed": parsed, "error": None}
        )
        self.assertIn(Capability.PARSED, device.capabilities)

    async def test_resolves_credential_scoped_to_triggering_user(self) -> None:
        run = MagicMock()
        run.id = 1
        run.triggered_by_id = 42
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor") as resolve_mock,
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.send_commands = AsyncMock(
                return_value=NetmikoCommandResult(
                    success=True,
                    output="Cisco IOS",
                    command_outputs={"show version": "Cisco IOS"},
                )
            )

            await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                    "parser": "none",
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        resolve_mock.assert_called_once_with(db, "lab-ssh", acting_user_id=42)

    async def test_missing_commands_raises(self) -> None:
        run = MagicMock()
        with self.assertRaises(ValueError):
            await execute(
                config={"credential_reference": "lab-ssh", "commands": ["  "]},
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_defaults_commands_when_missing_from_config(self) -> None:
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.send_commands = AsyncMock(
                return_value=NetmikoCommandResult(
                    success=True,
                    output="Cisco IOS",
                    command_outputs={"show version": "Cisco IOS"},
                )
            )

            outcomes = await execute(
                config={"credential_reference": "lab-ssh"},
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        self.assertEqual(
            outcomes[0].context.devices["device-1"].command_results["node-1"][0].command,
            "show version",
        )


    async def test_invalid_parser_raises(self) -> None:
        run = MagicMock()
        with self.assertRaises(ValueError):
            await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                    "parser": "bogus",
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_genie_parser_without_source_id_raises(self) -> None:
        run = MagicMock()
        with self.assertRaises(ValueError):
            await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                    "parser": "genie",
                    "pyats_source_id": "",
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_parser_none_leaves_parsed_empty(self) -> None:
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.send_commands = AsyncMock(
                return_value=NetmikoCommandResult(
                    success=True,
                    output="Cisco IOS",
                    command_outputs={"show version": "Cisco IOS"},
                )
            )

            outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                    "parser": "none",
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        device = outcomes[0].context.devices["device-1"]
        self.assertEqual(device.parsed, {})
        self.assertNotIn(Capability.PARSED, device.capabilities)

    async def test_genie_parsing_populates_parsed_and_capability(self) -> None:
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
            patch(
                "workflow_steps.run_command.enrichment.PyATSSourceConfigService"
            ) as source_service_cls,
            patch("workflow_steps.run_command.enrichment.service_factory") as service_factory_mock,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.send_commands = AsyncMock(
                return_value=NetmikoCommandResult(
                    success=True,
                    output="Cisco IOS",
                    command_outputs={"show version": "Cisco IOS raw output"},
                )
            )
            source_service_cls.return_value.resolve_credentials.return_value = MagicMock()
            shim = MagicMock()
            shim.parse_batch = AsyncMock(
                return_value={
                    "results": {
                        "device-1": {
                            "commands": {
                                "show version": {"parsed": {"version": "16.9"}, "error": None}
                            }
                        }
                    }
                }
            )
            service_factory_mock.get_pyats_app_service.return_value = shim

            outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                    "parser": "genie",
                    "pyats_source_id": "lab-pyats",
                    "parsed_output_key": "genie",
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        device = outcomes[0].context.devices["device-1"]
        self.assertEqual(
            device.parsed["genie"]["show version"]["parsed"], {"version": "16.9"}
        )
        self.assertIn(Capability.PARSED, device.capabilities)
        shim.parse_batch.assert_awaited_once()

    async def test_genie_per_command_error_does_not_fail_device(self) -> None:
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
            patch(
                "workflow_steps.run_command.enrichment.PyATSSourceConfigService"
            ) as source_service_cls,
            patch("workflow_steps.run_command.enrichment.service_factory") as service_factory_mock,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.send_commands = AsyncMock(
                return_value=NetmikoCommandResult(
                    success=True,
                    output="Cisco IOS",
                    command_outputs={"show version": "nonsense"},
                )
            )
            source_service_cls.return_value.resolve_credentials.return_value = MagicMock()
            shim = MagicMock()
            shim.parse_batch = AsyncMock(
                return_value={
                    "results": {
                        "device-1": {
                            "commands": {
                                "show version": {"parsed": None, "error": "ParserNotFound"}
                            }
                        }
                    }
                }
            )
            service_factory_mock.get_pyats_app_service.return_value = shim

            outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                    "parser": "genie",
                    "pyats_source_id": "lab-pyats",
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        self.assertEqual(len(outcomes), 1)
        device = outcomes[0].context.devices["device-1"]
        self.assertEqual(device.status, DeviceStatus.OK)
        self.assertIsNone(device.parsed["parsed"]["show version"]["parsed"])
        self.assertEqual(device.parsed["parsed"]["show version"]["error"], "ParserNotFound")

    async def test_genie_error_text_is_plain_and_capped_in_the_stored_run(self) -> None:
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
            patch(
                "workflow_steps.run_command.enrichment.PyATSSourceConfigService"
            ) as source_service_cls,
            patch("workflow_steps.run_command.enrichment.service_factory") as service_factory_mock,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.send_commands = AsyncMock(
                return_value=NetmikoCommandResult(
                    success=True,
                    output="Cisco IOS",
                    command_outputs={"show version": "nonsense"},
                )
            )
            source_service_cls.return_value.resolve_credentials.return_value = MagicMock()
            shim = MagicMock()
            shim.parse_batch = AsyncMock(
                return_value={
                    "results": {
                        "device-1": {
                            "commands": {"show version": {"parsed": None, "error": SHIM_ERROR}}
                        }
                    }
                }
            )
            service_factory_mock.get_pyats_app_service.return_value = shim

            outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                    "parser": "genie",
                    "pyats_source_id": "lab-pyats",
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        self.assertEqual(len(outcomes), 1)
        device = outcomes[0].context.devices["device-1"]
        self.assertEqual(device.status, DeviceStatus.OK)
        self.assertIsNone(device.parsed["parsed"]["show version"]["parsed"])
        stored = device.parsed["parsed"]["show version"]["error"]
        self.assertEqual(stored, ("Schema failed [31m " + "x" * 600)[:300] + "…")

    async def test_genie_infra_failure_does_not_fail_device(self) -> None:
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
            patch(
                "workflow_steps.run_command.enrichment.PyATSSourceConfigService"
            ) as source_service_cls,
            patch("workflow_steps.run_command.enrichment.service_factory") as service_factory_mock,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.send_commands = AsyncMock(
                return_value=NetmikoCommandResult(
                    success=True,
                    output="Cisco IOS",
                    command_outputs={"show version": "Cisco IOS"},
                )
            )
            source_service_cls.return_value.resolve_credentials.return_value = MagicMock()
            shim = MagicMock()
            shim.parse_batch = AsyncMock(side_effect=PyATSAPIError("shim unreachable"))
            service_factory_mock.get_pyats_app_service.return_value = shim

            outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                    "parser": "genie",
                    "pyats_source_id": "lab-pyats",
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        self.assertEqual(len(outcomes), 1)
        device = outcomes[0].context.devices["device-1"]
        self.assertEqual(device.status, DeviceStatus.OK)
        self.assertNotIn("parsed", device.parsed)

    async def test_genie_infra_failure_emits_one_warning_run_event(self) -> None:
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        event_context = MagicMock()
        with (
            patch("workflow_steps.common.run_session.object_session", return_value=db),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
            patch(
                "workflow_steps.run_command.enrichment.PyATSSourceConfigService"
            ) as source_service_cls,
            patch("workflow_steps.run_command.enrichment.service_factory") as service_factory_mock,
            patch(
                "workflow_steps.run_command.enrichment.current_run_event_context",
                return_value=event_context,
            ),
            patch("workflow_steps.run_command.enrichment.emit_run_event") as emit,
        ):
            netmiko_cls.return_value.send_commands = AsyncMock(
                return_value=NetmikoCommandResult(
                    success=True,
                    output="Cisco IOS",
                    command_outputs={"show version": "Cisco IOS"},
                )
            )
            source_service_cls.return_value.resolve_credentials.return_value = MagicMock()
            shim = MagicMock()
            shim.parse_batch = AsyncMock(
                side_effect=PyATSAPIError("shim timed out secret-detail", code="timeout")
            )
            service_factory_mock.get_pyats_app_service.return_value = shim

            outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                    "parser": "genie",
                    "pyats_source_id": "lab-pyats",
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        # the step still succeeds, but the operator is told the parsed output is missing
        self.assertEqual(outcomes[0].context.devices["device-1"].status, DeviceStatus.OK)
        emit.assert_called_once()
        self.assertIs(emit.call_args.args[0], event_context)
        kwargs = emit.call_args.kwargs
        self.assertEqual(kwargs["kind"], "genie_parse_skipped")
        self.assertEqual(kwargs["level"], "warning")
        message = str(kwargs["message"])
        self.assertIn("1 device", message)
        self.assertNotIn("secret-detail", message)

    async def test_textfsm_no_match_records_per_command_error_without_failing_device(
        self,
    ) -> None:
        """Mirrors test_genie_per_command_error_does_not_fail_device: netmiko
        falls back to raw text when no TextFSM template matches, which isn't
        valid JSON -- that must land as a per-command error, not a device
        failure, same as an unmatched Genie parser."""
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.send_commands = AsyncMock(
                return_value=NetmikoCommandResult(
                    success=True,
                    output="% Invalid input detected",
                    command_outputs={"show bogus": "% Invalid input detected"},
                )
            )

            outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show bogus"],
                    "parser": "textfsm",
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        self.assertEqual(len(outcomes), 1)
        device = outcomes[0].context.devices["device-1"]
        self.assertEqual(device.status, DeviceStatus.OK)
        self.assertIn(Capability.PARSED, device.capabilities)
        self.assertIsNone(device.parsed["parsed"]["show bogus"]["parsed"])
        self.assertIsNotNone(device.parsed["parsed"]["show bogus"]["error"])

    async def test_textfsm_media_type_follows_what_came_back_per_command(self) -> None:
        """W3a-04: a raw-text fallback must not be labelled JSON (filter-output would fail
        the device on it), and raw text that happens to be valid JSON is not a parse result."""
        rows = [{"hostname": "r1"}]
        with (
            patch("workflow_steps.common.run_session.object_session", return_value=MagicMock()),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            netmiko_cls.return_value.send_commands = AsyncMock(
                return_value=NetmikoCommandResult(
                    success=True,
                    output="",
                    command_outputs={
                        "show version": json.dumps(rows, indent=2),
                        "show clock": "12:00:00 UTC",
                        "show counter": "42",
                    },
                    structured_commands=["show version"],
                )
            )
            outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version", "show clock", "show counter"],
                    "parser": "textfsm",
                },
                context=WorkflowContext(
                    run_id="run-uuid-1", workflow_id="wf-1", devices={"device-1": _device()}
                ),
                run=MagicMock(id=1),
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        device = outcomes[0].context.devices["device-1"]
        media = {r.command: r.output_ref.media_type for r in device.command_results["node-1"]}
        self.assertEqual(
            media,
            {
                "show version": "application/json",
                "show clock": "text/plain",
                "show counter": "text/plain",
            },
        )
        parsed = device.parsed["parsed"]
        self.assertEqual(parsed["show version"]["parsed"], rows)
        self.assertIsNone(parsed["show clock"]["parsed"])
        self.assertIsNone(parsed["show counter"]["parsed"])
        self.assertIsNotNone(parsed["show counter"]["error"])

    async def test_exec_mode_auto_confirm_prompts_summary_suffix(self) -> None:
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.send_commands = AsyncMock(
                return_value=NetmikoCommandResult(
                    success=True,
                    output="ok",
                    command_outputs={"reload": "ok", "show version": "Cisco IOS"},
                    confirmed_prompts=["reload"],
                )
            )

            outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["reload", "show version"],
                    "parser": "none",
                    "auto_confirm_prompts": True,
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        device = outcomes[0].context.devices["device-1"]
        results = {r.command: r for r in device.command_results["node-1"]}
        self.assertIn("confirmation prompt auto-confirmed", results["reload"].summary)
        self.assertNotIn("confirmation prompt auto-confirmed", results["show version"].summary)
        self.assertTrue(netmiko.send_commands.call_args.kwargs["auto_confirm_prompts"])

    async def test_config_mode_success_stores_single_result(self) -> None:
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.deploy_config = AsyncMock(
                return_value=NetmikoDeployResult(success=True, config_output="ok")
            )

            outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["interface Gi0/0", "no shutdown"],
                    "execution_mode": "config_mode",
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        device = outcomes[0].context.devices["device-1"]
        results = device.command_results["node-1"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].command, "run-command-config-mode")
        netmiko.send_commands.assert_not_called()

    async def test_config_mode_failure_stores_session_log_artifact(self) -> None:
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.deploy_config = AsyncMock(
                return_value=NetmikoDeployResult(
                    success=False,
                    error="Pattern not detected",
                    session_log="LAB(config-if)#",
                )
            )

            outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["interface Gi0/0"],
                    "execution_mode": "config_mode",
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        self.assertEqual(len(outcomes), 2)
        failed_device = outcomes[1].context.devices["device-1"]
        results = failed_device.command_results["node-1"]
        self.assertEqual(results[0].command, "run-command-config-mode")
        self.assertEqual(results[1].command, "netmiko-session-log")

    async def test_config_mode_write_config_after_execution_stores_save_result(self) -> None:
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.deploy_config = AsyncMock(
                return_value=NetmikoDeployResult(
                    success=True, config_output="ok", save_output="ok"
                )
            )

            outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["interface Gi0/0"],
                    "execution_mode": "config_mode",
                    "write_config_after_execution": True,
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        device = outcomes[0].context.devices["device-1"]
        results = device.command_results["node-1"]
        self.assertEqual(results[1].command, "copy running-config startup-config")
        self.assertTrue(netmiko.deploy_config.call_args.kwargs["write_config"])

    async def test_parser_with_config_mode_raises(self) -> None:
        run = MagicMock()
        with self.assertRaises(ValueError):
            await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["interface Gi0/0"],
                    "parser": "textfsm",
                    "execution_mode": "config_mode",
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_parser_with_auto_confirm_prompts_raises(self) -> None:
        run = MagicMock()
        with self.assertRaises(ValueError):
            await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                    "parser": "genie",
                    "pyats_source_id": "lab-pyats",
                    "auto_confirm_prompts": True,
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_dry_run_exec_mode_skips_netmiko_and_populates_dry_run_results(self) -> None:
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.send_commands = AsyncMock()

            outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                    "parser": "none",
                    "dry_run": True,
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        self.assertEqual(outcomes[0].name, "success")
        device = outcomes[0].context.devices["device-1"]
        netmiko.send_commands.assert_not_called()
        self.assertNotIn("node-1", device.command_results)
        preview = device.dry_run_results["node-1"]
        self.assertTrue(preview["would_execute"])
        self.assertEqual(preview["execution_mode"], "exec_mode")
        self.assertEqual(preview["commands"], ["show version"])
        self.assertEqual(device.status, DeviceStatus.OK)

    async def _config_mode(self, devices: dict[str, DeviceContext], deploy: AsyncMock):  # noqa: ANN202
        with (
            patch("workflow_steps.common.run_session.object_session", return_value=MagicMock()),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            netmiko_cls.return_value.deploy_config = deploy
            return await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["interface Gi0/0", "no shutdown"],
                    "execution_mode": "config_mode",
                },
                context=WorkflowContext(run_id="run-uuid-1", workflow_id="wf-1", devices=devices),
                run=MagicMock(id=1),
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_config_mode_exception_fails_only_that_device(self) -> None:
        async def _deploy(**kwargs):  # noqa: ANN202, ANN003
            if kwargs["host"] == "bad":
                raise ConnectionError("no route")
            return NetmikoDeployResult(success=True, config_output="ok")

        bad = _device("bad").model_copy(update={"hostname": "bad", "primary_ip4": None})
        outcomes = await self._config_mode(
            {"good": _device("good"), "bad": bad}, AsyncMock(side_effect=_deploy)
        )

        by_name = {o.name: o for o in outcomes}
        self.assertEqual(set(by_name["success"].context.devices), {"good"})
        failed = by_name["failure"].context.devices["bad"]
        self.assertEqual(failed.status, DeviceStatus.FAILED)
        self.assertEqual(failed.errors[-1].code, "connectionerror")
        self.assertEqual(failed.errors[-1].step_id, "run-command")
        # the driver text is never stored (decision S4): the class name stands in for it
        self.assertEqual(failed.errors[-1].message, "ConnectionError")
        self.assertEqual(by_name["success"].summary, "ran 2 command(s) on 1 device(s)")
        self.assertEqual(by_name["failure"].summary, "1 device(s) failed")

    async def test_config_mode_device_without_host_fails_without_deploying(self) -> None:
        nohost = _device("nohost").model_copy(update={"hostname": None, "primary_ip4": None})
        deploy = AsyncMock()

        outcomes = await self._config_mode({"nohost": nohost}, deploy)

        deploy.assert_not_called()
        failed = next(o for o in outcomes if o.name == "failure").context.devices["nohost"]
        self.assertEqual(failed.errors[-1].code, "missing_host")
        self.assertEqual(failed.errors[-1].failure, INVALID_INPUT)

    async def test_config_mode_rejected_commands_keep_the_stored_rows_on_the_failed_device(
        self,
    ) -> None:
        deploy = AsyncMock(
            return_value=NetmikoDeployResult(
                success=False,
                config_output="x",
                error="refused",
                failure=FailureInfo(phase="config", kind="config_rejected"),
            )
        )

        outcomes = await self._config_mode({"d": _device("d")}, deploy)

        failed = next(o for o in outcomes if o.name == "failure").context.devices["d"]
        self.assertEqual(failed.errors[-1].code, "command_failed")
        self.assertEqual(failed.errors[-1].message, "run-command (config_mode) failed")
        self.assertEqual(
            failed.errors[-1].failure, FailureInfo(phase="config", kind="config_rejected")
        )
        self.assertEqual(len(failed.command_results["node-1"]), 1)

    async def test_dry_run_config_mode_skips_netmiko_and_populates_dry_run_results(self) -> None:
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.deploy_config = AsyncMock()

            outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["interface Gi0/0", "no shutdown"],
                    "execution_mode": "config_mode",
                    "dry_run": True,
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        self.assertEqual(outcomes[0].name, "success")
        device = outcomes[0].context.devices["device-1"]
        netmiko.deploy_config.assert_not_called()
        self.assertNotIn("node-1", device.command_results)
        preview = device.dry_run_results["node-1"]
        self.assertTrue(preview["would_execute"])
        self.assertEqual(preview["execution_mode"], "config_mode")
        self.assertEqual(preview["commands"], ["interface Gi0/0", "no shutdown"])

    async def test_dry_run_multiple_steps_keyed_by_node_id(self) -> None:
        """Two dry-run steps in the same workflow must not clobber each
        other's preview -- dry_run_results is keyed by node_id."""
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            netmiko_cls.return_value.send_commands = AsyncMock()

            first_outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                    "dry_run": True,
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )
            intermediate_device = first_outcomes[0].context.devices["device-1"]

            second_outcomes = await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show ip route"],
                    "dry_run": True,
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": intermediate_device},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-2",
                device_sessions=MagicMock(),
            )

        final_device = second_outcomes[0].context.devices["device-1"]
        dry_run_bag = final_device.dry_run_results
        self.assertEqual(dry_run_bag["node-1"]["commands"], ["show version"])
        self.assertEqual(dry_run_bag["node-2"]["commands"], ["show ip route"])

    async def test_write_config_after_execution_with_exec_mode_raises(self) -> None:
        run = MagicMock()
        with self.assertRaises(ValueError):
            await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                    "execution_mode": "exec_mode",
                    "write_config_after_execution": True,
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_retry_backoff_seconds_passed_through_to_send_commands(self) -> None:
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.send_commands = AsyncMock(
                return_value=NetmikoCommandResult(
                    success=True,
                    output="Cisco IOS",
                    command_outputs={"show version": "Cisco IOS"},
                )
            )

            await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                    "retry_backoff_seconds": [10, 20, 30],
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        retry_policy = netmiko.send_commands.call_args.kwargs["retry"]
        self.assertEqual(retry_policy.backoff_seconds, (10, 20, 30))
        self.assertEqual(retry_policy.max_attempts, 4)

    async def test_retry_backoff_seconds_defaults_to_no_retry(self) -> None:
        run = MagicMock()
        run.id = 1
        db = MagicMock()
        with (
            patch(
                "workflow_steps.common.run_session.object_session",
                return_value=db,
            ),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            netmiko = netmiko_cls.return_value
            netmiko.send_commands = AsyncMock(
                return_value=NetmikoCommandResult(
                    success=True,
                    output="Cisco IOS",
                    command_outputs={"show version": "Cisco IOS"},
                )
            )

            await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        retry_policy = netmiko.send_commands.call_args.kwargs["retry"]
        self.assertEqual(retry_policy.backoff_seconds, ())
        self.assertEqual(retry_policy.max_attempts, 1)

    async def test_retry_backoff_seconds_out_of_bounds_raises(self) -> None:
        run = MagicMock()
        with self.assertRaises(ValueError):
            await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                    "retry_backoff_seconds": [0],
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_retry_backoff_seconds_too_many_entries_raises(self) -> None:
        run = MagicMock()
        with self.assertRaises(ValueError):
            await execute(
                config={
                    "credential_reference": "lab-ssh",
                    "commands": ["show version"],
                    "retry_backoff_seconds": [10, 10, 10, 10, 10, 10],
                },
                context=WorkflowContext(
                    run_id="run-uuid-1",
                    workflow_id="wf-1",
                    devices={"device-1": _device()},
                ),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def _exec_mode(self, devices: dict[str, DeviceContext], result: NetmikoCommandResult):  # noqa: ANN202
        run = MagicMock()
        run.id = 1
        with (
            patch("workflow_steps.common.run_session.object_session", return_value=MagicMock()),
            patch_ssh_credential("workflow_steps.run_command.executor"),
            patch("workflow_steps.run_command.executor.NetmikoService") as netmiko_cls,
        ):
            send = AsyncMock(return_value=result)
            netmiko_cls.return_value.send_commands = send
            outcomes = await execute(
                config={"credential_reference": "lab-ssh", "commands": ["show version"]},
                context=WorkflowContext(run_id="r", workflow_id="w", devices=devices),
                run=run,
                artifact_service=InMemoryArtifactService(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )
        return {o.name: o for o in outcomes}, send

    async def test_exec_mode_device_without_host_fails_without_connecting(self) -> None:
        nohost = _device("nohost").model_copy(update={"hostname": None, "primary_ip4": None})
        ok = NetmikoCommandResult(success=True, command_outputs={"show version": "IOS"})

        by_name, send = await self._exec_mode({"nohost": nohost, "good": _device("good")}, ok)

        send.assert_awaited_once()
        self.assertEqual(set(by_name["success"].context.devices), {"good"})
        failed = by_name["failure"].context.devices["nohost"]
        self.assertEqual(failed.status, DeviceStatus.FAILED)
        self.assertEqual(
            (failed.errors[-1].code, failed.errors[-1].step_id, failed.errors[-1].node_id),
            ("missing_host", "run-command", "node-1"),
        )
        self.assertEqual(failed.errors[-1].failure, INVALID_INPUT)

    async def test_exec_mode_failed_command_keeps_its_rows_on_the_failed_device(self) -> None:
        rejected = FailureInfo(phase="command", kind="command_error", hint="check_command_syntax")
        result = NetmikoCommandResult(
            success=False,
            command_outputs={"show version": "% Invalid input"},
            error="% Invalid input detected",
            failure=rejected,
        )

        by_name, _ = await self._exec_mode({"d1": _device("d1")}, result)

        failed = by_name["failure"].context.devices["d1"]
        self.assertEqual(failed.errors[-1].code, "command_failed")
        self.assertEqual(failed.errors[-1].failure, rejected)
        rows = failed.command_results["node-1"]
        self.assertEqual([row.command for row in rows], ["show version"])
        self.assertFalse(rows[0].success)


if __name__ == "__main__":
    unittest.main()

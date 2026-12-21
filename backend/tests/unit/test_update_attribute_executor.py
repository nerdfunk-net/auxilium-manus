"""Tests for update-attribute executor."""

from __future__ import annotations

import os
import unittest
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

from core.crypto import EncryptionService
from models.workflow_context import Capability, DeviceContext, DeviceStatus, WorkflowContext
from services.workflow_context.attribute_path import resolve_device_attribute
from services.workflow_context.secret_fields import is_sealed_secret, seal_secret, unwrap_secret
from workflow_steps.update_attribute.executor import execute

_ENC = EncryptionService("test-secret-key-for-update-attribute")


def _device(
    device_id: str,
    *,
    name: str | None = None,
    attribute_bags: dict | None = None,
) -> DeviceContext:
    resolved_name = name or device_id
    return DeviceContext(
        id=device_id,
        name=resolved_name,
        hostname=resolved_name,
        attribute_bags=attribute_bags or {},
        capabilities={Capability.IDENTITY},
        status=DeviceStatus.OK,
    )


@patch.dict(os.environ, {"CREDENTIAL_ENCRYPTION_KEY": "test-secret-key-for-update-attribute"})
class UpdateAttributeExecutorTests(unittest.IsolatedAsyncioTestCase):
    async def test_fixed_mode_writes_literal_value(self) -> None:
        run = MagicMock()
        context = WorkflowContext(
            run_id="run-1",
            workflow_id="wf-1",
            devices={"dev-1": _device("dev-1")},
        )

        outcomes = await execute(
            config={
                "attributes": [
                    {
                        "mode": "fixed",
                        "destination_path": "custom.location",
                        "fixed_value": "office-a",
                    }
                ],
            },
            context=context,
            run=run,
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )

        self.assertEqual(len(outcomes), 1)
        updated = outcomes[0].context.devices["dev-1"]
        self.assertEqual(resolve_device_attribute(updated, "custom.location"), "office-a")
        self.assertIn(Capability.ATTRIBUTES, updated.capabilities)

    async def test_a_flat_single_update_config_is_refused(self) -> None:
        # W4-14: the pre-list shape is gone; the panel writes ``attributes``.
        context = WorkflowContext(
            run_id="run-1", workflow_id="wf-1", devices={"dev-1": _device("dev-1")}
        )

        with self.assertRaisesRegex(ValueError, "attributes must be a list"):
            await execute(
                config={
                    "mode": "fixed",
                    "destination_path": "custom.location",
                    "fixed_value": "office-a",
                },
                context=context,
                run=MagicMock(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_the_single_update_metadata_keys_are_gone(self) -> None:
        context = WorkflowContext(
            run_id="run-1", workflow_id="wf-1", devices={"dev-1": _device("dev-1")}
        )

        outcomes = await execute(
            config={
                "attributes": [
                    {"mode": "fixed", "destination_path": "custom.location", "fixed_value": "a"}
                ]
            },
            context=context,
            run=MagicMock(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )

        metadata = outcomes[0].context.metadata
        self.assertEqual(metadata["node-1.attribute_count"], 1)
        self.assertEqual(metadata["node-1.destination_paths"], ["custom.location"])
        for key in ("node-1.mode", "node-1.destination_path", "node-1.source_path"):
            self.assertNotIn(key, metadata)

    async def test_multiple_attributes_applied_in_order(self) -> None:
        run = MagicMock()
        context = WorkflowContext(
            run_id="run-1",
            workflow_id="wf-1",
            devices={"dev-1": _device("dev-1", name="l123-router-1.local.zz")},
        )

        outcomes = await execute(
            config={
                "attributes": [
                    {
                        "mode": "fixed",
                        "destination_path": "custom.site",
                        "fixed_value": "office-a",
                    },
                    {
                        "mode": "regex",
                        "source_path": "device.name",
                        "destination_path": "custom.location",
                        "pattern": r"^([^-]+)-",
                        "destination_template": r"DC-\1",
                    },
                ],
            },
            context=context,
            run=run,
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )

        updated = outcomes[0].context.devices["dev-1"]
        self.assertEqual(resolve_device_attribute(updated, "custom.site"), "office-a")
        self.assertEqual(resolve_device_attribute(updated, "custom.location"), "DC-l123")
        self.assertEqual(outcomes[0].context.metadata["node-1.attribute_count"], 2)
        self.assertEqual(outcomes[0].context.metadata["node-1.write_count"], 2)

    async def test_regex_mode_skips_when_pattern_does_not_match(self) -> None:
        run = MagicMock()
        context = WorkflowContext(
            run_id="run-1",
            workflow_id="wf-1",
            devices={"dev-1": _device("dev-1", name="switchonly.local.zz")},
        )

        outcomes = await execute(
            config={
                "attributes": [
                    {
                        "mode": "regex",
                        "source_path": "device.name",
                        "destination_path": "custom.location",
                        "pattern": r"^([^-]+)-",
                        "destination_template": r"DC-\1",
                    }
                ],
            },
            context=context,
            run=run,
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )

        updated = outcomes[0].context.devices["dev-1"]
        self.assertIsNone(resolve_device_attribute(updated, "custom.location"))
        self.assertEqual(outcomes[0].context.metadata["node-1.skipped_count"], 1)

    async def test_regex_mode_writes_expanded_value(self) -> None:
        run = MagicMock()
        context = WorkflowContext(
            run_id="run-1",
            workflow_id="wf-1",
            devices={"dev-1": _device("dev-1", name="l123-router-1.local.zz")},
        )

        outcomes = await execute(
            config={
                "attributes": [
                    {
                        "mode": "regex",
                        "source_path": "device.name",
                        "destination_path": "custom.location",
                        "pattern": r"^([^-]+)-",
                        "destination_template": r"DC-\1",
                    }
                ],
            },
            context=context,
            run=run,
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )

        updated = outcomes[0].context.devices["dev-1"]
        self.assertEqual(resolve_device_attribute(updated, "custom.location"), "DC-l123")
        self.assertEqual(outcomes[0].context.metadata["node-1.updated_count"], 1)

    async def test_fixed_mode_writing_known_secret_path_is_sealed(self) -> None:
        run = MagicMock()
        context = WorkflowContext(
            run_id="run-1",
            workflow_id="wf-1",
            devices={"dev-1": _device("dev-1")},
        )

        outcomes = await execute(
            config={
                "attributes": [
                    {
                        "mode": "fixed",
                        "destination_path": "tacacs.shared_secret",
                        "fixed_value": "mykey",
                    }
                ],
            },
            context=context,
            run=run,
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )

        updated = outcomes[0].context.devices["dev-1"]
        stored = updated.attribute_bags["tacacs"]["shared_secret"]
        self.assertTrue(is_sealed_secret(stored))
        self.assertEqual(unwrap_secret(stored), "mykey")

    async def test_sealed_source_fails_that_device_only(self) -> None:
        """Regression for the sealing bypass: update-attribute must not rehydrate a sealed secret
        and copy it into an arbitrary plaintext destination. It fails that device closed (DN-A)
        while the other devices go on."""
        sealed = seal_secret("s3cr3t", encryption=_ENC)
        secret_device = _device("dev-1", attribute_bags={"tacacs": {"shared_secret": sealed}})
        plain_device = _device("dev-2", attribute_bags={"tacacs": {"shared_secret": "plain"}})
        context = WorkflowContext(
            run_id="run-1",
            workflow_id="wf-1",
            devices={"dev-1": secret_device, "dev-2": plain_device},
        )

        outcomes = await execute(
            config={
                "attributes": [
                    {
                        "mode": "regex",
                        "source_path": "tacacs.shared_secret",
                        "destination_path": "backup.token",
                        "pattern": r"(.*)",
                        "destination_template": r"\1",
                    }
                ],
            },
            context=context,
            run=MagicMock(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )

        by_name = {o.name: o for o in outcomes}
        self.assertEqual(list(by_name["success"].context.devices), ["dev-2"])
        failed = by_name["failure"].context.devices["dev-1"]
        self.assertEqual(failed.errors[-1].code, "source_is_secret")
        self.assertEqual(failed.errors[-1].failure.kind, "bad_request")
        self.assertIn("sealed secret", failed.errors[-1].message)
        self.assertNotIn("backup", failed.attribute_bags)

    async def test_bad_configuration_still_raises(self) -> None:
        context = WorkflowContext(
            run_id="run-1", workflow_id="wf-1", devices={"dev-1": _device("dev-1")}
        )
        with self.assertRaises(ValueError):
            await execute(
                config={
                    "attributes": [{"mode": "regex", "source_path": "", "destination_path": "x.y"}]
                },
                context=context,
                run=MagicMock(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def _run_template(self, device: DeviceContext, template: str, **extra):
        context = WorkflowContext(run_id="run-1", workflow_id="wf-1", devices={"dev-1": device})
        outcomes = await execute(
            config={
                "attributes": [
                    {
                        "mode": "template",
                        "destination_path": "device.name",
                        "template": template,
                        **extra,
                    }
                ],
            },
            context=context,
            run=MagicMock(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        return outcomes[0]

    async def test_template_mode_appends_domain_to_device_name(self) -> None:
        device = _device("dev-1", name="router1").model_copy(
            update={
                "parsed": {"cisco_config": {"running": {"identity": {"domain_name": "local.zz"}}}}
            }
        )

        outcome = await self._run_template(
            device, "{device.name}.{parsed.cisco_config.running.identity.domain_name}"
        )

        updated = outcome.context.devices["dev-1"]
        self.assertEqual(updated.name, "router1.local.zz")
        self.assertEqual(outcome.context.metadata["node-1.write_count"], 1)

    async def test_template_mode_reads_attribute_bags_and_keeps_literals(self) -> None:
        device = _device("dev-1", attribute_bags={"nautobot": {"site": {"name": "dc1"}}})

        outcome = await self._run_template(device, "{nautobot.site.name}-{device.name}")

        self.assertEqual(outcome.context.devices["dev-1"].name, "dc1-dev-1")

    async def test_template_mode_skips_when_placeholder_unresolved(self) -> None:
        device = _device("dev-1", name="router1")

        outcome = await self._run_template(device, "{device.name}.{parsed.missing.path}")

        self.assertEqual(outcome.context.devices["dev-1"].name, "router1")
        self.assertEqual(outcome.context.metadata["node-1.write_count"], 0)
        self.assertEqual(outcome.context.metadata["node-1.skipped_count"], 1)

    async def test_template_mode_requires_template(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            await self._run_template(_device("dev-1"), "   ")

        self.assertIn("template is required", str(ctx.exception))


class DestinationPlaceholderTests(unittest.IsolatedAsyncioTestCase):
    """destination_path may hold {placeholders} inside a [...] selector (dynamic interface name)."""

    async def _run(self, device: DeviceContext, attributes: list[dict]) -> DeviceContext:
        context = WorkflowContext(run_id="r", workflow_id="w", devices={device.id: device})
        outcomes = await execute(
            config={"attributes": attributes},
            context=context,
            run=MagicMock(),
            artifact_service=MagicMock(),
            node_id="n",
            device_sessions=MagicMock(),
        )
        return outcomes[0].context.devices[device.id]

    async def test_interface_name_and_value_come_from_the_device(self) -> None:
        device = _device(
            "dev-1", attribute_bags={"custom": {"ifname": "Ethernet0/0", "mac": "aabb.cc00.0100"}}
        )
        updated = await self._run(
            device,
            [
                {
                    "mode": "template",
                    "destination_path": "nautobot.interfaces[name={custom.ifname}].mac_address",
                    "template": "{custom.mac}",
                }
            ],
        )
        self.assertEqual(
            updated.attribute_bags["nautobot"]["interfaces"],
            [{"name": "Ethernet0/0", "mac_address": "aabb.cc00.0100"}],
        )

    async def test_unresolved_placeholder_in_destination_skips_the_device(self) -> None:
        device = _device("dev-1")
        updated = await self._run(
            device,
            [
                {
                    "mode": "fixed",
                    "destination_path": "nautobot.interfaces[name={custom.missing}].mtu",
                    "fixed_value": "1500",
                }
            ],
        )
        self.assertNotIn("nautobot", updated.attribute_bags)

    async def test_two_attributes_for_the_same_interface_share_one_item(self) -> None:
        device = _device("dev-1")
        updated = await self._run(
            device,
            [
                {"mode": "fixed", "destination_path": "nautobot.interfaces[name=Gi0/0].mtu",
                 "fixed_value": "9000"},
                {"mode": "fixed", "destination_path": "nautobot.interfaces[name=Gi0/0].duplex",
                 "fixed_value": "full"},
            ],
        )
        self.assertEqual(
            updated.attribute_bags["nautobot"]["interfaces"],
            [{"name": "Gi0/0", "mtu": "9000", "duplex": "full"}],
        )


class TimestampModeTests(unittest.IsolatedAsyncioTestCase):
    """mode "timestamp": parse a date of unknown format, write it in the author's format."""

    async def _run(self, devices: list[DeviceContext], attribute: dict) -> list:
        context = WorkflowContext(
            run_id="r", workflow_id="w", devices={device.id: device for device in devices}
        )
        return await execute(
            config={"attributes": [attribute]},
            context=context,
            run=MagicMock(),
            artifact_service=MagicMock(),
            node_id="n",
            device_sessions=MagicMock(),
        )

    @staticmethod
    def _attribute(**overrides: object) -> dict:
        return {
            "mode": "timestamp",
            "source_path": "csv.warranty_end",
            "destination_path": "custom.warranty_end",
            "output_format": "%Y-%m-%d",
            **overrides,
        }

    async def test_mixed_source_formats_are_written_as_the_nautobot_date(self) -> None:
        texts = {"d1": "21-Dec-2026", "d2": "2026/12/21 15:39", "d3": "21 December 2026"}
        devices = [
            _device(key, attribute_bags={"csv": {"warranty_end": text}})
            for key, text in texts.items()
        ]

        outcomes = await self._run(devices, self._attribute())

        self.assertEqual([o.name for o in outcomes], ["success"])
        for key in texts:
            updated = outcomes[0].context.devices[key]
            self.assertEqual(resolve_device_attribute(updated, "custom.warranty_end"), "2026-12-21")
        self.assertEqual(outcomes[0].context.metadata["n.write_count"], 3)

    async def test_output_format_is_the_authors(self) -> None:
        device = _device("d1", attribute_bags={"csv": {"warranty_end": "2026-Dec-21"}})

        outcomes = await self._run([device], self._attribute(output_format="%d.%m.%Y"))

        updated = outcomes[0].context.devices["d1"]
        self.assertEqual(resolve_device_attribute(updated, "custom.warranty_end"), "21.12.2026")

    async def test_day_first_is_the_default_and_can_be_switched_off(self) -> None:
        device = _device("d1", attribute_bags={"csv": {"warranty_end": "03/04/2026"}})

        default = await self._run([device], self._attribute())
        month_first = await self._run([device], self._attribute(dayfirst=False))

        self.assertEqual(
            resolve_device_attribute(default[0].context.devices["d1"], "custom.warranty_end"),
            "2026-04-03",
        )
        self.assertEqual(
            resolve_device_attribute(month_first[0].context.devices["d1"], "custom.warranty_end"),
            "2026-03-04",
        )

    async def test_input_formats_are_tried_first(self) -> None:
        device = _device("d1", attribute_bags={"csv": {"warranty_end": "03/04/2026"}})

        outcomes = await self._run([device], self._attribute(input_formats=["%m/%d/%Y"]))

        updated = outcomes[0].context.devices["d1"]
        self.assertEqual(resolve_device_attribute(updated, "custom.warranty_end"), "2026-03-04")

    async def test_unparseable_value_is_skipped_by_default(self) -> None:
        device = _device("d1", attribute_bags={"csv": {"warranty_end": "unknown"}})

        outcomes = await self._run([device], self._attribute())

        self.assertEqual([o.name for o in outcomes], ["success"])
        updated = outcomes[0].context.devices["d1"]
        self.assertIsNone(resolve_device_attribute(updated, "custom.warranty_end"))
        self.assertEqual(outcomes[0].context.metadata["n.skipped_count"], 1)

    async def test_unparseable_value_fails_the_device_when_asked(self) -> None:
        bad = _device("d1", attribute_bags={"csv": {"warranty_end": "unknown"}})
        good = _device("d2", attribute_bags={"csv": {"warranty_end": "21-Dec-2026"}})

        outcomes = await self._run([bad, good], self._attribute(on_unparseable="fail"))

        by_name = {o.name: o for o in outcomes}
        self.assertEqual(list(by_name["success"].context.devices), ["d2"])
        failed = by_name["failure"].context.devices["d1"]
        self.assertEqual(failed.errors[-1].code, "unparseable_timestamp")
        self.assertEqual(failed.errors[-1].failure.kind, "bad_request")
        self.assertIn("csv.warranty_end", failed.errors[-1].message)
        self.assertNotIn("custom", failed.attribute_bags)

    async def test_unresolved_source_is_skipped_even_when_unparseable_fails(self) -> None:
        device = _device("d1")

        outcomes = await self._run([device], self._attribute(on_unparseable="fail"))

        self.assertEqual([o.name for o in outcomes], ["success"])
        self.assertEqual(outcomes[0].context.metadata["n.skipped_count"], 1)

    @patch.dict(os.environ, {"CREDENTIAL_ENCRYPTION_KEY": "test-secret-key-for-update-attribute"})
    async def test_sealed_source_fails_that_device(self) -> None:
        sealed = seal_secret("21-Dec-2026", encryption=_ENC)
        device = _device("d1", attribute_bags={"csv": {"warranty_end": sealed}})

        outcomes = await self._run([device], self._attribute())

        failed = {o.name: o for o in outcomes}["failure"].context.devices["d1"]
        self.assertEqual(failed.errors[-1].code, "source_is_secret")

    async def test_destination_placeholder_is_expanded(self) -> None:
        device = _device(
            "d1", attribute_bags={"csv": {"warranty_end": "21-Dec-2026", "slot": "primary"}}
        )

        outcomes = await self._run(
            [device],
            self._attribute(destination_path="nautobot.interfaces[name={csv.slot}].end_date"),
        )

        updated = outcomes[0].context.devices["d1"]
        self.assertEqual(
            updated.attribute_bags["nautobot"]["interfaces"],
            [{"name": "primary", "end_date": "2026-12-21"}],
        )

    async def test_output_format_is_required_and_validated(self) -> None:
        device = _device("d1", attribute_bags={"csv": {"warranty_end": "21-Dec-2026"}})

        for bad in ["", "   ", "no codes"]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "output_format"):
                await self._run([device], self._attribute(output_format=bad))

    async def test_bad_options_are_refused_before_any_device_runs(self) -> None:
        device = _device("d1", attribute_bags={"csv": {"warranty_end": "21-Dec-2026"}})

        with self.assertRaisesRegex(ValueError, "on_unparseable"):
            await self._run([device], self._attribute(on_unparseable="explode"))
        with self.assertRaisesRegex(ValueError, "input format"):
            await self._run([device], self._attribute(input_formats=["plain"]))
        with self.assertRaisesRegex(ValueError, "input_formats"):
            await self._run([device], self._attribute(input_formats="%d/%m/%Y"))
        with self.assertRaisesRegex(ValueError, "source_path is required"):
            await self._run([device], self._attribute(source_path=" "))

    async def test_now_writes_the_current_date_without_a_source_value(self) -> None:
        devices = [_device("d1"), _device("d2")]

        with patch(
            "services.workflow_context.attribute_date.utc_now",
            return_value=datetime(2026, 12, 21, 23, 30, tzinfo=UTC),
        ):
            outcomes = await self._run(devices, self._attribute(source_path="now()"))

        self.assertEqual([o.name for o in outcomes], ["success"])
        for key in ("d1", "d2"):
            updated = outcomes[0].context.devices[key]
            self.assertEqual(resolve_device_attribute(updated, "custom.warranty_end"), "2026-12-21")
        self.assertEqual(outcomes[0].context.metadata["n.write_count"], 2)

    async def test_now_honours_the_output_format(self) -> None:
        with patch(
            "services.workflow_context.attribute_date.utc_now",
            return_value=datetime(2026, 12, 21, 23, 30, 5, tzinfo=UTC),
        ):
            outcomes = await self._run(
                [_device("d1")],
                self._attribute(source_path=" NOW() ", output_format="%Y-%m-%dT%H:%M:%S"),
            )

        updated = outcomes[0].context.devices["d1"]
        self.assertEqual(
            resolve_device_attribute(updated, "custom.warranty_end"), "2026-12-21T23:30:05"
        )

    async def test_now_with_an_offset_writes_a_future_date(self) -> None:
        with patch(
            "services.workflow_context.attribute_date.utc_now",
            return_value=datetime(2026, 12, 21, 23, 30, tzinfo=UTC),
        ):
            outcomes = await self._run(
                [_device("d1")], self._attribute(source_path="now() + 1y - 2d")
            )

        updated = outcomes[0].context.devices["d1"]
        self.assertEqual(resolve_device_attribute(updated, "custom.warranty_end"), "2027-12-19")

    async def test_a_malformed_now_expression_fails_the_step_once(self) -> None:
        for bad in ["now() + 5x", "now(1)", "now() +", "now() 30d"]:
            with (
                self.subTest(bad=bad),
                self.assertRaisesRegex(ValueError, r"update-attribute.*now\(\)"),
            ):
                await self._run([_device("d1")], self._attribute(source_path=bad))

    async def test_an_incomplete_value_is_skipped_not_filled_from_today(self) -> None:
        devices = [
            _device(f"d{i}", attribute_bags={"csv": {"warranty_end": text}})
            for i, text in enumerate(["2026", "Dec", "15:39", "7"])
        ]

        outcomes = await self._run(devices, self._attribute())

        self.assertEqual([o.name for o in outcomes], ["success"])
        self.assertEqual(outcomes[0].context.metadata["n.write_count"], 0)
        self.assertEqual(outcomes[0].context.metadata["n.skipped_count"], 4)

    async def test_too_many_input_formats_are_refused_at_config_time(self) -> None:
        with self.assertRaisesRegex(ValueError, "at most"):
            await self._run([_device("d1")], self._attribute(input_formats=["%d/%m/%Y"] * 21))

    async def test_a_known_secret_destination_is_sealed(self) -> None:
        device = _device("d1", attribute_bags={"csv": {"warranty_end": "21-Dec-2026"}})

        outcomes = await self._run(
            [device], self._attribute(destination_path="tacacs.shared_secret")
        )

        stored = outcomes[0].context.devices["d1"].attribute_bags["tacacs"]["shared_secret"]
        self.assertTrue(is_sealed_secret(stored))
        self.assertEqual(unwrap_secret(stored), "2026-12-21")

    async def test_a_timestamp_entry_and_a_fixed_entry_share_one_list(self) -> None:
        device = _device("d1", attribute_bags={"csv": {"warranty_end": "unknown"}})
        context = WorkflowContext(run_id="r", workflow_id="w", devices={"d1": device})

        outcomes = await execute(
            config={
                "attributes": [
                    self._attribute(),
                    {"mode": "fixed", "destination_path": "custom.owner", "fixed_value": "ops"},
                ]
            },
            context=context,
            run=MagicMock(),
            artifact_service=MagicMock(),
            node_id="n",
            device_sessions=MagicMock(),
        )

        updated = outcomes[0].context.devices["d1"]
        self.assertIsNone(resolve_device_attribute(updated, "custom.warranty_end"))
        self.assertEqual(resolve_device_attribute(updated, "custom.owner"), "ops")
        self.assertEqual(outcomes[0].context.metadata["n.write_count"], 1)

    async def test_flags_accept_string_booleans(self) -> None:
        device = _device("d1", attribute_bags={"csv": {"warranty_end": "03/04/2026"}})

        outcomes = await self._run([device], self._attribute(dayfirst="false"))

        updated = outcomes[0].context.devices["d1"]
        self.assertEqual(resolve_device_attribute(updated, "custom.warranty_end"), "2026-03-04")


if __name__ == "__main__":
    unittest.main()

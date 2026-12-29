"""Tests for add-to-nautobot executor (mocked Nautobot service layer, no network)."""

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from models.workflow_context import (
    Capability,
    DeviceContext,
    DeviceStatus,
    WorkflowContext,
)
from services.nautobot.common.exceptions import NautobotAPIError
from tests.unit._step_helpers import make_run
from workflow_steps.add_to_nautobot.config import get_config
from workflow_steps.add_to_nautobot.executor import execute

_BASE_CONFIG = {
    **get_config(),
    "nautobot_source_id": "prod-lab",
    "device_fields": {
        "name": {"enabled": True, "value": "{name}"},
        "role": {"enabled": True, "value": "access-switch"},
        "status": {"enabled": True, "value": "active"},
        "location": {"enabled": True, "value": "dc1"},
        "device_type": {"enabled": True, "value": "C9300-24T"},
    },
}


def _device(
    device_id: str, *, name: str | None = None, nautobot_bag: dict | None = None
) -> DeviceContext:
    resolved_name = name or device_id
    return DeviceContext(
        id=device_id,
        name=resolved_name,
        hostname=resolved_name,
        source="list",
        capabilities={Capability.IDENTITY},
        status=DeviceStatus.OK,
        attribute_bags={"nautobot": nautobot_bag} if nautobot_bag is not None else {},
    )


def _context(devices: dict[str, DeviceContext]) -> WorkflowContext:
    return WorkflowContext(run_id="run-uuid-1", workflow_id="wf-1", devices=devices)


def _setting() -> MagicMock:
    """Sentinel marking "the Nautobot source resolves"; truthiness is all that matters."""
    return MagicMock()


def _creation_service(create_device: AsyncMock) -> MagicMock:
    instance = MagicMock()
    instance.create_device = create_device
    return instance


def _patches(*, setting=None, creation_service_instance=None):
    if setting is None:
        resolve_patch = patch(
            "workflow_steps.common.nautobot_step.resolve_nautobot_credentials",
            side_effect=ValueError(
                "add-to-nautobot: Nautobot source 'prod-lab' not found in settings"
            ),
        )
    else:
        resolve_patch = patch(
            "workflow_steps.common.nautobot_step.resolve_nautobot_credentials",
            return_value=MagicMock(),
        )
    return (
        patch(
            "workflow_steps.common.run_session.object_session",
            return_value=MagicMock(),
        ),
        resolve_patch,
        patch(
            "service_factory.get_nautobot_app_service",
            return_value=MagicMock(),
        ),
        patch(
            "workflow_steps.add_to_nautobot.executor.DeviceCreationService",
            return_value=creation_service_instance,
        ),
        patch(
            "workflow_steps.common.nautobot_step.CredentialsBoundNautobotClient",
            return_value=MagicMock(),
        ),
    )


class AddToNautobotExecutorTests(unittest.IsolatedAsyncioTestCase):
    async def test_requires_nautobot_source_id(self) -> None:
        config = {**_BASE_CONFIG, "nautobot_source_id": ""}
        with self.assertRaises(ValueError):
            await execute(
                config=config,
                context=_context({"dev-1": _device("dev-1", name="router1")}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_empty_device_set_is_a_noop_success(self) -> None:
        outcomes = await execute(
            config=_BASE_CONFIG,
            context=_context({}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        self.assertEqual([o.name for o in outcomes], ["success"])
        self.assertEqual(outcomes[0].context.devices, {})

    async def test_missing_source_setting_raises(self) -> None:
        p1, p2, p3, p4, p5 = _patches(setting=None, creation_service_instance=MagicMock())
        with p1, p2, p3, p4, p5:
            with self.assertRaises(ValueError):
                await execute(
                    config=_BASE_CONFIG,
                    context=_context({"dev-1": _device("dev-1", name="router1")}),
                    run=make_run(),
                    artifact_service=MagicMock(),
                    node_id="node-1",
                    device_sessions=MagicMock(),
                )

    async def test_success_path_creates_device_and_enriches_context(self) -> None:
        create_device = AsyncMock(
            return_value={
                "success": True,
                "dry_run": False,
                "device_id": "nb-device-uuid-1",
                "device_name": "router1",
                "device": {"id": "nb-device-uuid-1", "name": "router1"},
                "interfaces_created": 0,
                "interfaces_failed": 0,
                "warnings": [],
                "errors": [],
            }
        )
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            outcomes = await execute(
                config=_BASE_CONFIG,
                context=_context({"dev-1": _device("dev-1", name="router1")}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        self.assertEqual(len(outcomes), 1)
        self.assertEqual(outcomes[0].name, "success")
        updated = outcomes[0].context.devices["dev-1"]
        self.assertEqual(updated.id, "nb-device-uuid-1")
        self.assertEqual(updated.source, "nautobot")
        self.assertIs(updated.status, DeviceStatus.OK)
        self.assertEqual(updated.attribute_bags["nautobot"]["id"], "nb-device-uuid-1")
        self.assertIn(Capability.ATTRIBUTES, updated.capabilities)

        create_device.assert_awaited_once()
        request = create_device.await_args.args[0]
        self.assertEqual(request.name, "router1")
        self.assertEqual(request.role, "access-switch")
        self.assertEqual(request.status, "active")
        self.assertEqual(request.location, "dc1")
        self.assertEqual(request.device_type, "C9300-24T")

    async def _run_with_result(self, result: dict):
        create_device = AsyncMock(return_value=result)
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(), creation_service_instance=_creation_service(create_device)
        )
        with p1, p2, p3, p4, p5:
            return await execute(
                config=_BASE_CONFIG,
                context=_context({"dev-1": _device("dev-1", name="router1")}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_interface_failure_routes_device_to_failure_with_created_id(self) -> None:
        outcomes = await self._run_with_result(
            {
                "success": True,
                "dry_run": False,
                "device_id": "nb-device-uuid-1",
                "device_name": "router1",
                "device": {"id": "nb-device-uuid-1"},
                "interfaces_created": 1,
                "interfaces_failed": 2,
                "warnings": [],
                "errors": [],
            }
        )
        by_name = {o.name: o for o in outcomes}
        self.assertEqual(by_name["success"].context.devices, {})
        failed = by_name["failure"].context.devices["dev-1"]
        self.assertEqual(failed.id, "nb-device-uuid-1")
        self.assertEqual(failed.errors[-1].code, "device_created_incomplete")
        self.assertIn("2 interface(s)", failed.errors[-1].message)
        self.assertEqual(failed.source, "nautobot")

    async def test_virtual_chassis_warning_routes_device_to_failure(self) -> None:
        outcomes = await self._run_with_result(
            {
                "success": True,
                "dry_run": False,
                "device_id": "nb-device-uuid-1",
                "device_name": "router1",
                "device": {"id": "nb-device-uuid-1"},
                "interfaces_failed": 0,
                "warnings": ["virtual chassis 'vc1' could not be assigned"],
                "errors": [],
            }
        )
        failed = next(o for o in outcomes if o.name == "failure")
        self.assertIn(
            "virtual chassis", next(iter(failed.context.devices.values())).errors[-1].message
        )

    async def test_secrets_group_reaches_request_from_config_and_bag(self) -> None:
        create_device = AsyncMock(
            return_value={
                "success": True,
                "dry_run": False,
                "device_id": "nb-device-uuid-1",
                "device_name": "router1",
                "device": {"id": "nb-device-uuid-1"},
                "errors": [],
            }
        )
        config = {
            **_BASE_CONFIG,
            "device_fields": {
                **_BASE_CONFIG["device_fields"],
                "secrets_group": {"enabled": True, "value": "{nautobot.origin}"},
            },
        }
        bag = {"secrets_group": {"id": "sg-1", "name": "ssh-creds"}}
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            await execute(
                config=config,
                context=_context({"dev-1": _device("dev-1", name="router1", nautobot_bag=bag)}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )
        request = create_device.await_args.args[0]
        self.assertEqual(request.secrets_group, "ssh-creds")

    async def test_tenant_reaches_request_from_bag(self) -> None:
        create_device = AsyncMock(
            return_value={
                "success": True,
                "dry_run": False,
                "device_id": "nb-device-uuid-1",
                "device_name": "router1",
                "device": {"id": "nb-device-uuid-1"},
                "errors": [],
            }
        )
        config = {
            **_BASE_CONFIG,
            "device_fields": {
                **_BASE_CONFIG["device_fields"],
                "tenant": {"enabled": True, "value": "{nautobot.origin}"},
            },
        }
        bag = {"tenant": {"id": "t-1", "name": "Acme"}}
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            await execute(
                config=config,
                context=_context({"dev-1": _device("dev-1", name="router1", nautobot_bag=bag)}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )
        self.assertEqual(create_device.await_args.args[0].tenant, "Acme")

    async def test_unresolved_secrets_group_fails_device(self) -> None:
        create_device = AsyncMock(
            side_effect=ValueError("Secrets group 'ghost' not found in Nautobot")
        )
        config = {
            **_BASE_CONFIG,
            "device_fields": {
                **_BASE_CONFIG["device_fields"],
                "secrets_group": {"enabled": True, "value": "ghost"},
            },
        }
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            outcomes = await execute(
                config=config,
                context=_context({"dev-1": _device("dev-1", name="router1")}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )
        failure = next(o for o in outcomes if o.name == "failure")
        device = failure.context.devices["dev-1"]
        self.assertIs(device.status, DeviceStatus.FAILED)
        self.assertIn("ghost", device.errors[0].message)

    async def test_dry_run_success_also_marks_attributes_capability(self) -> None:
        create_device = AsyncMock(return_value={"success": True, "dry_run": True, "errors": []})
        config = {**_BASE_CONFIG, "dry_run": True}
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            outcomes = await execute(
                config=config,
                context=_context({"dev-1": _device("dev-1", name="router1")}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        self.assertEqual(len(outcomes), 1)
        self.assertEqual(outcomes[0].name, "success")
        updated = outcomes[0].context.devices["dev-1"]
        self.assertIs(updated.status, DeviceStatus.OK)
        self.assertIn(Capability.ATTRIBUTES, updated.capabilities)
        # The preview is observable in the run result, like the other dry-run steps.
        self.assertEqual(
            updated.dry_run_results["node-1"],
            {"validated": True, "would_create_device": "router1", "would_create_interfaces": []},
        )

    async def test_dry_run_preview_names_the_interfaces_it_would_create(self) -> None:
        create_device = AsyncMock(return_value={"success": True, "dry_run": True, "errors": []})
        config = {
            **_BASE_CONFIG,
            "dry_run": True,
            "interfaces_source": "nautobot_origin",
        }
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            outcomes = await execute(
                config=config,
                context=_context(
                    {
                        "dev-1": _device(
                            "dev-1",
                            name="router1",
                            nautobot_bag={
                                "interfaces": [{"name": "Ethernet0/1"}, {"name": "Loopback0"}]
                            },
                        )
                    }
                ),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )
        preview = outcomes[0].context.devices["dev-1"].dry_run_results["node-1"]
        self.assertEqual(preview["would_create_interfaces"], ["Ethernet0/1", "Loopback0"])

    async def test_a_real_run_stores_no_preview(self) -> None:
        create_device = AsyncMock(
            return_value={
                "success": True,
                "dry_run": False,
                "device_id": "nb-1",
                "device_name": "router1",
                "interfaces_failed": 0,
                "warnings": [],
                "errors": [],
            }
        )
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            outcomes = await execute(
                config=_BASE_CONFIG,
                context=_context({"dev-1": _device("dev-1", name="router1")}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )
        for outcome in outcomes:
            for device in outcome.context.devices.values():
                self.assertEqual(device.dry_run_results, {})

    async def test_custom_fields_source_all_sends_every_bag_field(self) -> None:
        create_device = AsyncMock(
            return_value={
                "success": True,
                "dry_run": False,
                "device_id": "nb-device-uuid-3",
                "device_name": "router1",
                "device": {"id": "nb-device-uuid-3"},
                "interfaces_created": 0,
                "interfaces_failed": 0,
                "warnings": [],
                "errors": [],
            }
        )
        config = {**_BASE_CONFIG, "custom_fields_source": "nautobot_origin"}
        device = _device(
            "dev-1",
            name="router1",
            nautobot_bag={"custom_fields": {"net": "lab", "mounts": "rack1", "empty": None}},
        )
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            await execute(
                config=config,
                context=_context({"dev-1": device}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        request = create_device.await_args.args[0]
        self.assertEqual(request.custom_fields, {"net": "lab", "mounts": "rack1"})

    async def test_custom_fields_source_all_varies_per_device(self) -> None:
        create_device = AsyncMock(
            return_value={
                "success": True,
                "dry_run": False,
                "device_id": "nb-device-uuid-4",
                "device_name": "router",
                "device": {"id": "nb-device-uuid-4"},
                "interfaces_created": 0,
                "interfaces_failed": 0,
                "warnings": [],
                "errors": [],
            }
        )
        config = {**_BASE_CONFIG, "custom_fields_source": "nautobot_origin"}
        device_a = _device("dev-a", name="a", nautobot_bag={"custom_fields": {"net": "lab"}})
        device_b = _device("dev-b", name="b", nautobot_bag={"custom_fields": {"site": "hq"}})
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            await execute(
                config=config,
                context=_context({"dev-a": device_a, "dev-b": device_b}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        payloads = {
            call.args[0].name: call.args[0].custom_fields for call in create_device.await_args_list
        }
        self.assertEqual(payloads["a"], {"net": "lab"})
        self.assertEqual(payloads["b"], {"site": "hq"})

    async def test_interfaces_source_all_reads_bag_with_multiple_ips(self) -> None:
        create_device = AsyncMock(
            return_value={
                "success": True,
                "dry_run": False,
                "device_id": "nb-device-uuid-5",
                "device_name": "router1",
                "device": {"id": "nb-device-uuid-5"},
                "interfaces_created": 2,
                "interfaces_failed": 0,
                "warnings": [],
                "errors": [],
            }
        )
        config = {**_BASE_CONFIG, "interfaces_source": "nautobot_origin"}
        device = _device(
            "dev-1",
            name="router1",
            nautobot_bag={
                "interfaces": [
                    {
                        "name": "Loopback0",
                        "type": "VIRTUAL",
                        "status": {"name": "Active"},
                        "ip_addresses": [
                            {"address": "10.0.0.1/32"},
                            {"address": "10.0.0.2"},
                        ],
                    },
                    {"name": "Ethernet0/1", "status": "Active"},
                ]
            },
        )
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            await execute(
                config=config,
                context=_context({"dev-1": device}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        request = create_device.await_args.args[0]
        self.assertEqual(len(request.interfaces), 2)
        loopback = next(i for i in request.interfaces if i["name"] == "Loopback0")
        self.assertEqual(loopback["type"], "VIRTUAL")
        self.assertEqual(loopback["status"], "Active")
        self.assertEqual(
            loopback["ip_addresses"],
            [
                {"address": "10.0.0.1/32", "namespace": "Global"},
                {"address": "10.0.0.2/24", "namespace": "Global"},
            ],
        )
        eth = next(i for i in request.interfaces if i["name"] == "Ethernet0/1")
        self.assertEqual(eth["status"], "Active")
        self.assertNotIn("ip_addresses", eth)

    async def test_interfaces_source_all_empty_bag_creates_no_interfaces(self) -> None:
        create_device = AsyncMock(
            return_value={
                "success": True,
                "dry_run": False,
                "device_id": "nb-device-uuid-6",
                "device_name": "router1",
                "device": {"id": "nb-device-uuid-6"},
                "interfaces_created": 0,
                "interfaces_failed": 0,
                "warnings": [],
                "errors": [],
            }
        )
        config = {**_BASE_CONFIG, "interfaces_source": "nautobot_origin"}
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            await execute(
                config=config,
                context=_context({"dev-1": _device("dev-1", name="router1")}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        request = create_device.await_args.args[0]
        self.assertEqual(request.interfaces, [])

    async def test_invalid_custom_fields_source_raises(self) -> None:
        config = {**_BASE_CONFIG, "custom_fields_source": "bogus"}
        with self.assertRaises(ValueError):
            await execute(
                config=config,
                context=_context({"dev-1": _device("dev-1", name="router1")}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_invalid_interfaces_source_raises(self) -> None:
        config = {**_BASE_CONFIG, "interfaces_source": "bogus"}
        with self.assertRaises(ValueError):
            await execute(
                config=config,
                context=_context({"dev-1": _device("dev-1", name="router1")}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_missing_required_field_fails_only_that_device(self) -> None:
        create_device = AsyncMock(
            return_value={
                "success": True,
                "dry_run": False,
                "device_id": "nb-device-uuid-2",
                "device_name": "router2",
                "device": {"id": "nb-device-uuid-2", "name": "router2"},
                "interfaces_created": 0,
                "interfaces_failed": 0,
                "warnings": [],
                "errors": [],
            }
        )
        config = {
            **_BASE_CONFIG,
            "device_fields": {
                **_BASE_CONFIG["device_fields"],
                "role": {"enabled": True, "value": ""},
            },
        }
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            outcomes = await execute(
                config=config,
                context=_context({"dev-1": _device("dev-1", name="router1")}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        self.assertEqual(len(outcomes), 2)
        names = {outcome.name for outcome in outcomes}
        self.assertEqual(names, {"success", "failure"})
        failure_outcome = next(o for o in outcomes if o.name == "failure")
        failed = failure_outcome.context.devices["dev-1"]
        self.assertIs(failed.status, DeviceStatus.FAILED)
        self.assertIn("role", failed.errors[-1].message)
        create_device.assert_not_awaited()

    async def test_create_device_exception_fails_only_that_device(self) -> None:
        create_device = AsyncMock(side_effect=RuntimeError("Nautobot returned 400"))
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            outcomes = await execute(
                config=_BASE_CONFIG,
                context=_context(
                    {
                        "dev-1": _device("dev-1", name="router1"),
                        "dev-2": _device("dev-2", name="router2"),
                    }
                ),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        # Both devices attempt creation and both fail identically here since the
        # mock always raises; assert the step still returns without raising and
        # marks every failed device, rather than aborting the whole run. The
        # success outcome is still emitted (empty devices), same as
        # update-nautobot-device.
        names = {outcome.name for outcome in outcomes}
        self.assertEqual(names, {"success", "failure"})
        success_outcome = next(o for o in outcomes if o.name == "success")
        failure_outcome = next(o for o in outcomes if o.name == "failure")
        self.assertEqual(len(success_outcome.context.devices), 0)
        self.assertEqual(len(failure_outcome.context.devices), 2)
        for device in failure_outcome.context.devices.values():
            self.assertIs(device.status, DeviceStatus.FAILED)

    async def test_an_unexpected_create_error_shows_only_its_class_name(self) -> None:
        secret = "driver text with 10.9.9.9 and a token"
        create_device = AsyncMock(side_effect=RuntimeError(secret))
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(), creation_service_instance=_creation_service(create_device)
        )
        with p1, p2, p3, p4, p5:
            outcomes = await execute(
                config=_BASE_CONFIG,
                context=_context({"dev-1": _device("dev-1", name="router1")}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )
        failed = next(o for o in outcomes if o.name == "failure").context.devices["dev-1"]
        self.assertEqual(failed.errors[-1].message, "RuntimeError")
        self.assertNotIn(secret, repr(failed.errors))
        self.assertEqual(failed.errors[-1].failure.kind, "internal_error")

    async def test_a_nautobot_create_error_keeps_its_sanitised_text(self) -> None:
        create_device = AsyncMock(
            side_effect=NautobotAPIError(
                "REST request failed with status 400: role: this field is required",
                http_status=400,
            )
        )
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(), creation_service_instance=_creation_service(create_device)
        )
        with p1, p2, p3, p4, p5:
            outcomes = await execute(
                config=_BASE_CONFIG,
                context=_context({"dev-1": _device("dev-1", name="router1")}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )
        failed = next(o for o in outcomes if o.name == "failure").context.devices["dev-1"]
        self.assertIn("role: this field is required", failed.errors[-1].message)

    async def test_duplicate_device_error_gets_stable_code(self) -> None:
        create_device = AsyncMock(
            side_effect=NautobotAPIError(
                "REST request failed with status 400: "
                '{"__all__":["A device named \'LAB\' with no tenant already exists in this '
                "location: City A. Device names must be unique when tenant is None and "
                "DEVICE_UNIQUENESS='location_tenant_name'.\"]}"
            )
        )
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            outcomes = await execute(
                config=_BASE_CONFIG,
                context=_context({"dev-1": _device("dev-1", name="LAB")}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        failure_outcome = next(o for o in outcomes if o.name == "failure")
        failed = failure_outcome.context.devices["dev-1"]
        self.assertEqual(failed.errors[-1].code, "device_already_exists")

    async def _failed_error_for_rest_400(self, body: dict):
        """Run the step with a real client turning a Nautobot 400 ``body`` into the error."""
        from services.nautobot.client import NautobotService
        from services.nautobot.credentials import NautobotCredentials

        response = MagicMock()
        response.status_code = 400
        response.json.return_value = body
        response.text = "ignored"
        client = MagicMock()
        client.request = AsyncMock(return_value=response)
        service = NautobotService()
        service._client_verify = client
        service._client_no_verify = client
        credentials = NautobotCredentials(url="http://nautobot.test", token="tok", timeout=5.0)

        async def create_device(_request: object) -> dict:
            return await service.rest_request("dcim/devices/", credentials, method="POST", data={})

        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(AsyncMock(side_effect=create_device)),
        )
        with (
            p1,
            p2,
            p3,
            p4,
            p5,
            patch(
                "services.nautobot.client.validate_source_transport_async",
                AsyncMock(return_value="http://nautobot.test"),
            ),
        ):
            outcomes = await execute(
                config=_BASE_CONFIG,
                context=_context({"dev-1": _device("dev-1", name="device-1")}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )
        failed = next(o for o in outcomes if o.name == "failure").context.devices["dev-1"]
        return failed.errors[-1]

    async def test_duplicate_error_from_the_client_keeps_nautobots_reason(self) -> None:
        """The client puts Nautobot's validation text in the message: it must reach the
        device error and still select the stable ``device_already_exists`` code."""
        reason = (
            "A device named 'device-1' with no tenant already exists in this location: City A. "
            "Device names must be unique when tenant is None."
        )
        error = await self._failed_error_for_rest_400({"__all__": [reason]})
        self.assertEqual(error.code, "device_already_exists")
        self.assertIn(reason, error.message)
        self.assertIsNotNone(error.failure)
        self.assertEqual(error.failure.kind, "already_exists")

    async def test_global_name_uniqueness_error_is_a_duplicate_name(self) -> None:
        error = await self._failed_error_for_rest_400(
            {"name": ["device with this name already exists."]}
        )
        self.assertEqual(error.code, "device_already_exists")

    async def test_duplicate_asset_tag_is_not_a_duplicate_name(self) -> None:
        """Routing ``device_already_exists`` to an update looks the device up by name; an
        asset-tag collision means no device with this name was involved."""
        error = await self._failed_error_for_rest_400(
            {"asset_tag": ["device with this asset tag already exists."]}
        )
        self.assertNotEqual(error.code, "device_already_exists")
        self.assertIn("asset tag already exists", error.message)
        self.assertIsNotNone(error.failure)
        self.assertNotEqual(error.failure.kind, "already_exists")

    async def test_duplicate_name_together_with_another_field_error_is_not_routed(self) -> None:
        error = await self._failed_error_for_rest_400(
            {
                "name": ["device with this name already exists."],
                "asset_tag": ["device with this asset tag already exists."],
            }
        )
        self.assertNotEqual(error.code, "device_already_exists")

    async def test_preflight_failure_reports_the_problems_and_changes_nothing(self) -> None:
        create_device = AsyncMock(
            return_value={
                "success": False,
                "dry_run": False,
                "device_id": None,
                "errors": ["Interface eth0: type is required", "Namespace 'black' not found"],
                "warnings": [],
            }
        )
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            outcomes = await execute(
                config=_BASE_CONFIG,
                context=_context({"dev-1": _device("dev-1", name="LAB")}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        failed = next(o for o in outcomes if o.name == "failure").context.devices["dev-1"]
        error = failed.errors[-1]
        self.assertEqual(error.code, "preflight_failed")
        self.assertIn("Interface eth0: type is required", error.message)
        self.assertIn("Namespace 'black' not found", error.message)
        self.assertEqual(failed.id, "dev-1")
        self.assertEqual(failed.source, "list")
        self.assertIs(failed.status, DeviceStatus.FAILED)

    async def test_refresh_attributes_merges_bag_and_keeps_upstream_interfaces(self) -> None:
        """Regression test: creating a device must not wipe out `interfaces` (or any
        other key) an upstream step like config-to-attributes already wrote into the
        device's `nautobot` attribute bag — the create response has no `interfaces`
        key of its own (it's a separate Nautobot resource), so overwriting the whole
        bag with it silently dropped them before update-nautobot-device ever ran."""
        create_device = AsyncMock(
            return_value={
                "success": True,
                "dry_run": False,
                "device_id": "nb-device-uuid-7",
                "device_name": "LAB",
                "device": {
                    "id": "nb-device-uuid-7",
                    "name": "LAB",
                    "location": {"id": "loc-uuid-1"},
                },
                "interfaces_created": 0,
                "interfaces_failed": 0,
                "warnings": [],
                "errors": [],
            }
        )
        device = _device(
            "dev-1",
            name="LAB",
            nautobot_bag={"interfaces": [{"name": "Ethernet0/1"}]},
        )
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            outcomes = await execute(
                config=_BASE_CONFIG,
                context=_context({"dev-1": device}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        updated = outcomes[0].context.devices["dev-1"]
        bag = updated.attribute_bags["nautobot"]
        self.assertEqual(bag["interfaces"], [{"name": "Ethernet0/1"}])
        self.assertEqual(bag["id"], "nb-device-uuid-7")
        self.assertEqual(bag["location"], {"id": "loc-uuid-1"})

    async def test_refresh_attributes_after_create_disabled_leaves_device_untouched(self) -> None:
        create_device = AsyncMock(
            return_value={
                "success": True,
                "dry_run": False,
                "device_id": "nb-device-uuid-8",
                "device_name": "LAB",
                "device": {"id": "nb-device-uuid-8", "name": "LAB"},
                "interfaces_created": 0,
                "interfaces_failed": 0,
                "warnings": [],
                "errors": [],
            }
        )
        config = {**_BASE_CONFIG, "refresh_attributes_after_create": False}
        device = _device(
            "dev-1",
            name="LAB",
            nautobot_bag={"interfaces": [{"name": "Ethernet0/1"}]},
        )
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            outcomes = await execute(
                config=config,
                context=_context({"dev-1": device}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        updated = outcomes[0].context.devices["dev-1"]
        # id/source untouched (still the pre-create workflow identity) ...
        self.assertEqual(updated.id, "dev-1")
        self.assertEqual(updated.source, "list")
        # ... and the bag is exactly what it was before create-device ran.
        self.assertEqual(
            updated.attribute_bags["nautobot"], {"interfaces": [{"name": "Ethernet0/1"}]}
        )
        self.assertIs(updated.status, DeviceStatus.OK)

    async def test_unrelated_api_error_keeps_generic_code(self) -> None:
        create_device = AsyncMock(
            side_effect=NautobotAPIError("REST request failed with status 400: bad request")
        )
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(),
            creation_service_instance=_creation_service(create_device),
        )
        with p1, p2, p3, p4, p5:
            outcomes = await execute(
                config=_BASE_CONFIG,
                context=_context({"dev-1": _device("dev-1", name="router1")}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        failure_outcome = next(o for o in outcomes if o.name == "failure")
        failed = failure_outcome.context.devices["dev-1"]
        self.assertEqual(failed.errors[-1].code, "nautobotapierror")


class RedundancyGroupsTests(unittest.IsolatedAsyncioTestCase):
    _OK = {
        "success": True,
        "dry_run": False,
        "device_id": "nb-1",
        "device_name": "r1",
        "device": {"id": "nb-1"},
        "interfaces_created": 1,
        "interfaces_failed": 0,
        "warnings": [],
        "errors": [],
    }
    _BAG = {
        "interfaces": [
            {
                "name": "Vlan200",
                "interface_redundancy_groups": [
                    {
                        "protocol": "HSRP",
                        "protocol_group_id": "0",
                        "virtual_ip": {"address": "192.168.180.100/24"},
                        "priority": 110,
                    }
                ],
            }
        ]
    }

    async def _run(self, config: dict) -> AsyncMock:
        create_device = AsyncMock(return_value=self._OK)
        p1, p2, p3, p4, p5 = _patches(
            setting=_setting(), creation_service_instance=_creation_service(create_device)
        )
        with p1, p2, p3, p4, p5:
            await execute(
                config=config,
                context=_context({"d": _device("d", name="r1", nautobot_bag=self._BAG)}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )
        return create_device

    async def test_off_by_default(self) -> None:
        create = await self._run({**_BASE_CONFIG, "interfaces_source": "nautobot_origin"})
        request = create.await_args.args[0]
        self.assertIsNone(request.redundancy_name_pattern)

    async def test_enabled_reaches_the_request_with_the_groups(self) -> None:
        config = {
            **_BASE_CONFIG,
            "interfaces_source": "nautobot_origin",
            "redundancy_groups": {
                "enabled": True,
                "name_pattern": "grp-{next}",
                "status": "Planned",
            },
        }
        request = (await self._run(config)).await_args.args[0]
        self.assertEqual(request.redundancy_name_pattern, "grp-{next}")
        self.assertEqual(request.redundancy_group_status, "Planned")
        group = request.interfaces[0]["interface_redundancy_groups"][0]
        self.assertEqual(group["protocol"], "hsrp")
        self.assertEqual(group["virtual_ip"], {"address": "192.168.180.100/24"})

    async def test_enabled_with_manual_source_is_refused(self) -> None:
        config = {**_BASE_CONFIG, "redundancy_groups": {"enabled": True}}
        with self.assertRaisesRegex(ValueError, "nautobot_origin"):
            await self._run(config)

    async def test_bad_pattern_is_refused(self) -> None:
        config = {
            **_BASE_CONFIG,
            "interfaces_source": "nautobot_origin",
            "redundancy_groups": {"enabled": True, "name_pattern": "nope"},
        }
        with self.assertRaisesRegex(ValueError, r"\{next\}"):
            await self._run(config)


if __name__ == "__main__":
    unittest.main()


class AddToNautobotMissingDeviceFieldsTests(unittest.TestCase):
    """D8 (W14-03): the panel no longer writes ``device_fields`` into a new node."""

    def test_missing_device_fields_fall_back_to_the_step_defaults(self) -> None:
        from workflow_steps.add_to_nautobot.executor import _parse_config

        for config in (
            {"nautobot_source_id": "nb"},
            {"nautobot_source_id": "nb", "device_fields": None},
        ):
            with self.subTest(config=config):
                parsed = _parse_config(config)
                self.assertEqual(parsed.raw_device_fields, get_config()["device_fields"])

    def test_an_explicit_empty_device_fields_stays_empty(self) -> None:
        from workflow_steps.add_to_nautobot.executor import _parse_config

        parsed = _parse_config({"nautobot_source_id": "nb", "device_fields": {}})
        self.assertEqual(parsed.raw_device_fields, {})

"""Tests for the set-default-attributes step executor."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from models.workflow_context import Capability, DeviceContext, DeviceStatus, WorkflowContext
from workflow_steps.set_default_attributes.config import get_config
from workflow_steps.set_default_attributes.executor import execute


def _device(device_id: str, *, nautobot_bag: dict | None = None) -> DeviceContext:
    return DeviceContext(
        id=device_id,
        name=device_id,
        hostname=device_id,
        source="list",
        capabilities={Capability.IDENTITY},
        status=DeviceStatus.OK,
        attribute_bags={"nautobot": nautobot_bag} if nautobot_bag is not None else {},
    )


def _run() -> MagicMock:
    run = MagicMock()
    run.id = "run-1"
    return run


def _context(devices: dict[str, DeviceContext]) -> WorkflowContext:
    return WorkflowContext(run_id="run-1", workflow_id="wf-1", devices=devices)


class SetDefaultAttributesConfigShapeTests(unittest.IsolatedAsyncioTestCase):
    """W4-11: a list where a mapping belongs is a configuration error, not an internal error."""

    async def _execute(self, config: dict) -> None:
        await execute(
            config=config,
            context=_context({"dev-1": _device("dev-1")}),
            run=_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )

    async def test_attributes_must_be_a_mapping(self) -> None:
        with self.assertRaisesRegex(ValueError, "set-default-attributes: attributes must be"):
            await self._execute({**get_config(), "attributes": ["role"]})

    async def test_git_settings_must_be_a_mapping(self) -> None:
        with self.assertRaisesRegex(ValueError, "set-default-attributes: git must be"):
            await self._execute({**get_config(), "mode": "git", "git": "repo-1"})

    async def test_a_missing_attributes_block_is_still_an_empty_default_set(self) -> None:
        await self._execute({**get_config(), "attributes": None})


class SetDefaultAttributesManualModeTests(unittest.IsolatedAsyncioTestCase):
    async def test_seeds_empty_bag(self) -> None:
        config = {
            **get_config(),
            "attributes": {
                **get_config()["attributes"],
                "role": {"enabled": True, "value": "Network"},
                "status": {"enabled": True, "value": "Active"},
            },
        }
        outcomes = await execute(
            config=config,
            context=_context({"dev-1": _device("dev-1")}),
            run=_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )

        self.assertEqual(len(outcomes), 1)
        device = outcomes[0].context.devices["dev-1"]
        self.assertEqual(device.attribute_bags["nautobot"]["role"], {"name": "Network"})
        self.assertEqual(device.attribute_bags["nautobot"]["status"], {"name": "Active"})
        self.assertIn(Capability.ATTRIBUTES, device.capabilities)

    async def test_seeds_secrets_group(self) -> None:
        config = {
            **get_config(),
            "attributes": {
                **get_config()["attributes"],
                "secrets_group": {"enabled": True, "value": "ssh-creds"},
            },
        }
        outcomes = await execute(
            config=config,
            context=_context({"dev-1": _device("dev-1")}),
            run=_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        bag = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]
        self.assertEqual(bag["secrets_group"], {"name": "ssh-creds"})

    async def test_git_mode_seeds_secrets_group(self) -> None:
        config = {
            **get_config(),
            "mode": "git",
            "git": {"git_repository_id": 1, "filename_pattern": "*.yaml"},
        }
        with patch(
            "workflow_steps.set_default_attributes.executor.load_yaml_from_git_source",
            return_value={"devices": {"secrets_group": "ssh-creds"}},
        ):
            outcomes = await execute(
                config=config,
                context=_context({"dev-1": _device("dev-1")}),
                run=_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )
        bag = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]
        self.assertEqual(bag["secrets_group"], {"name": "ssh-creds"})

    async def test_overwrite_false_skips_existing_value(self) -> None:
        config = {
            **get_config(),
            "overwrite": False,
            "attributes": {
                **get_config()["attributes"],
                "role": {"enabled": True, "value": "Network"},
            },
        }
        existing = _device("dev-1", nautobot_bag={"role": {"name": "Existing"}})
        outcomes = await execute(
            config=config,
            context=_context({"dev-1": existing}),
            run=_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        device = outcomes[0].context.devices["dev-1"]
        self.assertEqual(device.attribute_bags["nautobot"]["role"], {"name": "Existing"})

    async def test_flag_given_as_string_false(self) -> None:
        config = {
            **get_config(),
            "overwrite": "false",  # the string "false" used to count as true
            "attributes": {
                **get_config()["attributes"],
                "role": {"enabled": True, "value": "Network"},
            },
        }
        existing = _device("dev-1", nautobot_bag={"role": {"name": "Existing"}})
        outcomes = await execute(
            config=config,
            context=_context({"dev-1": existing}),
            run=_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        device = outcomes[0].context.devices["dev-1"]
        self.assertEqual(device.attribute_bags["nautobot"]["role"], {"name": "Existing"})

    async def test_overwrite_true_replaces_existing_value(self) -> None:
        config = {
            **get_config(),
            "overwrite": True,
            "attributes": {
                **get_config()["attributes"],
                "role": {"enabled": True, "value": "Network"},
            },
        }
        existing = _device("dev-1", nautobot_bag={"role": {"name": "Existing"}})
        outcomes = await execute(
            config=config,
            context=_context({"dev-1": existing}),
            run=_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        device = outcomes[0].context.devices["dev-1"]
        self.assertEqual(device.attribute_bags["nautobot"]["role"], {"name": "Network"})

    async def _run_interface_type(
        self,
        bag: dict | None,
        *,
        interface_type: str = "1000base-t",
        overwrite: bool = False,
        interfaces: list | None = None,
    ) -> dict:
        base = get_config()["attributes"]
        config = {
            **get_config(),
            "overwrite": overwrite,
            "attributes": {
                **base,
                "interface_type": {"enabled": True, "value": interface_type},
                "interfaces": interfaces or [],
            },
        }
        outcomes = await execute(
            config=config,
            context=_context({"dev-1": _device("dev-1", nautobot_bag=bag)}),
            run=_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        return outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]

    async def test_interface_type_fills_missing_type_and_keeps_other_fields(self) -> None:
        iface = {
            "name": "eth0",
            "description": "uplink",
            "ip_addresses": [
                {"address": "10.0.0.1/24", "parent": {"namespace": {"name": "black"}}}
            ],
        }
        bag = await self._run_interface_type({"name": "d1", "interfaces": [iface]})
        self.assertEqual(bag["interfaces"], [{**iface, "type": "1000base-t"}])
        self.assertNotIn("interface_type", bag)

    async def test_interface_type_keeps_existing_type(self) -> None:
        bag = await self._run_interface_type(
            {"interfaces": [{"name": "lo0", "type": "virtual"}, {"name": "eth0"}]}
        )
        self.assertEqual(
            bag["interfaces"],
            [{"name": "lo0", "type": "virtual"}, {"name": "eth0", "type": "1000base-t"}],
        )

    async def test_interface_type_blank_existing_type_is_filled(self) -> None:
        bag = await self._run_interface_type({"interfaces": [{"name": "eth0", "type": "  "}]})
        self.assertEqual(bag["interfaces"][0]["type"], "1000base-t")

    async def test_interface_type_overwrite_replaces_only_the_type(self) -> None:
        bag = await self._run_interface_type(
            {"interfaces": [{"name": "lo0", "type": "virtual", "description": "x"}]},
            overwrite=True,
        )
        self.assertEqual(
            bag["interfaces"], [{"name": "lo0", "type": "1000base-t", "description": "x"}]
        )

    async def test_interface_type_without_interfaces_is_noop(self) -> None:
        bag = await self._run_interface_type({"name": "d1"})
        self.assertEqual(bag, {"name": "d1"})

    async def test_interface_type_covers_interfaces_added_by_defaults(self) -> None:
        bag = await self._run_interface_type(
            {"interfaces": [{"name": "eth0"}]},
            interfaces=[{"name": "Loopback0"}, {"name": "mgmt0", "type": "other"}],
        )
        types = {i["name"]: i["type"] for i in bag["interfaces"]}
        self.assertEqual(types, {"eth0": "1000base-t", "Loopback0": "1000base-t", "mgmt0": "other"})

    async def test_interface_type_does_not_mutate_input_bag(self) -> None:
        original = {"interfaces": [{"name": "eth0"}]}
        await self._run_interface_type(original)
        self.assertEqual(original, {"interfaces": [{"name": "eth0"}]})

    async def test_interface_type_disabled_does_nothing(self) -> None:
        base = get_config()["attributes"]
        config = {
            **get_config(),
            "attributes": {**base, "interface_type": {"enabled": False, "value": "virtual"}},
        }
        outcomes = await execute(
            config=config,
            context=_context(
                {"dev-1": _device("dev-1", nautobot_bag={"interfaces": [{"name": "eth0"}]})}
            ),
            run=_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        bag = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]
        self.assertEqual(bag["interfaces"], [{"name": "eth0"}])

    async def test_device_type_and_custom_fields_and_interfaces(self) -> None:
        config = {
            **get_config(),
            "attributes": {
                **get_config()["attributes"],
                "device_type": {"enabled": True, "model": "", "manufacturer": "Cisco"},
                "custom_fields": {"net": {"enabled": True, "value": "lab"}},
                "interfaces": [
                    {
                        "name": "Ethernet0/0",
                        "type": "VIRTUAL",
                        "status": "Active",
                        "ip_addresses": ["192.168.178.240/24"],
                    }
                ],
            },
        }
        outcomes = await execute(
            config=config,
            context=_context({"dev-1": _device("dev-1")}),
            run=_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        bag = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]
        self.assertEqual(bag["device_type"], {"manufacturer": {"name": "Cisco"}})
        self.assertEqual(bag["custom_fields"], {"net": "lab"})
        self.assertEqual(
            bag["interfaces"],
            [
                {
                    "name": "Ethernet0/0",
                    "type": "VIRTUAL",
                    "status": {"name": "Active"},
                    "ip_addresses": [{"address": "192.168.178.240/24"}],
                }
            ],
        )

    async def test_no_devices_is_noop(self) -> None:
        config = {
            **get_config(),
            "attributes": {
                **get_config()["attributes"],
                "role": {"enabled": True, "value": "Network"},
            },
        }
        outcomes = await execute(
            config=config,
            context=_context({}),
            run=_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        self.assertEqual(len(outcomes), 1)
        self.assertEqual(outcomes[0].context.devices, {})

    async def test_the_step_has_no_type_key_and_ignores_a_leftover_one(self) -> None:
        """W4-11: the one-member `type` key is gone; the step is device-only."""
        self.assertNotIn("type", get_config())
        config = {
            **get_config(),
            "type": "ip_address",
            "attributes": {
                **get_config()["attributes"],
                "role": {"enabled": True, "value": "edge"},
            },
        }
        outcomes = await execute(
            config=config,
            context=_context({"dev-1": _device("dev-1")}),
            run=_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        self.assertEqual(outcomes[0].name, "success")
        bag = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]
        self.assertEqual(bag["role"], {"name": "edge"})

    async def test_invalid_mode_raises(self) -> None:
        config = {**get_config(), "mode": "bogus"}
        with self.assertRaises(ValueError):
            await execute(
                config=config,
                context=_context({"dev-1": _device("dev-1")}),
                run=_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )


class SetDefaultAttributesGitModeTests(unittest.IsolatedAsyncioTestCase):
    async def test_git_mode_merges_parsed_devices_block(self) -> None:
        config = {
            **get_config(),
            "mode": "git",
            "git": {"git_repository_id": 7, "filename_pattern": "defaults.yaml"},
        }
        with patch(
            "workflow_steps.set_default_attributes.executor.load_yaml_from_git_source",
            return_value={"devices": {"role": "Network", "status": "Active"}},
        ) as mocked:
            outcomes = await execute(
                config=config,
                context=_context({"dev-1": _device("dev-1")}),
                run=_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        mocked.assert_called_once_with(
            git_repository_id=7,
            filename_pattern="defaults.yaml",
            step_id="set-default-attributes",
            directory="",
        )
        device = outcomes[0].context.devices["dev-1"]
        self.assertEqual(device.attribute_bags["nautobot"]["role"], {"name": "Network"})
        self.assertEqual(device.attribute_bags["nautobot"]["status"], {"name": "Active"})

    async def test_git_mode_missing_devices_key_raises(self) -> None:
        config = {
            **get_config(),
            "mode": "git",
            "git": {"git_repository_id": 7, "filename_pattern": "defaults.yaml"},
        }
        with patch(
            "workflow_steps.set_default_attributes.executor.load_yaml_from_git_source",
            return_value={"not_devices": {}},
        ):
            with self.assertRaises(ValueError):
                await execute(
                    config=config,
                    context=_context({"dev-1": _device("dev-1")}),
                    run=_run(),
                    artifact_service=MagicMock(),
                    node_id="node-1",
                    device_sessions=MagicMock(),
                )

    async def test_git_mode_propagates_loader_error(self) -> None:
        config = {
            **get_config(),
            "mode": "git",
            "git": {"git_repository_id": None, "filename_pattern": ""},
        }
        with patch(
            "workflow_steps.set_default_attributes.executor.load_yaml_from_git_source",
            side_effect=ValueError(
                "set-default-attributes: git_repository_id is not configured"
            ),
        ):
            with self.assertRaises(ValueError):
                await execute(
                    config=config,
                    context=_context({"dev-1": _device("dev-1")}),
                    run=_run(),
                    artifact_service=MagicMock(),
                    node_id="node-1",
                    device_sessions=MagicMock(),
                )



class SetDefaultAttributesListValueTests(unittest.IsolatedAsyncioTestCase):
    """Tags and multi-select custom fields are picked as lists and stay lists."""

    async def _bags(
        self, attributes: dict, devices: dict[str, DeviceContext], *, overwrite: bool = False
    ) -> dict[str, dict]:
        outcomes = await execute(
            config={**get_config(), "overwrite": overwrite, "attributes": attributes},
            context=_context(devices),
            run=_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        return {
            key: device.attribute_bags["nautobot"]
            for key, device in outcomes[0].context.devices.items()
        }

    async def test_selected_tags_are_applied_whole_even_with_a_comma_in_a_name(self) -> None:
        attributes = {"tags": {"enabled": True, "value": ["prod", "a, b", " "]}}
        bags = await self._bags(attributes, {"dev-1": _device("dev-1")})
        self.assertEqual(bags["dev-1"]["tags"], ["prod", "a, b"])

    async def test_a_multi_select_custom_field_stays_a_list(self) -> None:
        attributes = {"custom_fields": {"zones": {"enabled": True, "value": ["dmz", "lan"]}}}
        bags = await self._bags(
            attributes, {"dev-1": _device("dev-1"), "dev-2": _device("dev-2")}
        )
        self.assertEqual(bags["dev-1"]["custom_fields"], {"zones": ["dmz", "lan"]})
        self.assertIsNot(
            bags["dev-1"]["custom_fields"]["zones"], bags["dev-2"]["custom_fields"]["zones"]
        )

    async def test_an_empty_selection_applies_nothing(self) -> None:
        attributes = {
            "tags": {"enabled": True, "value": []},
            "custom_fields": {"zones": {"enabled": True, "value": []}},
        }
        outcomes = await execute(
            config={**get_config(), "attributes": attributes},
            context=_context({"dev-1": _device("dev-1")}),
            run=_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        self.assertNotIn("nautobot", outcomes[0].context.devices["dev-1"].attribute_bags)

    async def test_overwrite_decides_whether_an_existing_selection_is_replaced(self) -> None:
        attributes = {"custom_fields": {"zones": {"enabled": True, "value": ["lan"]}}}
        existing = {"custom_fields": {"zones": ["dmz"]}}
        for overwrite, expected in ((False, ["dmz"]), (True, ["lan"])):
            with self.subTest(overwrite=overwrite):
                bags = await self._bags(
                    attributes,
                    {"dev-1": _device("dev-1", nautobot_bag=existing)},
                    overwrite=overwrite,
                )
                self.assertEqual(bags["dev-1"]["custom_fields"]["zones"], expected)



class SetDefaultAttributesNativeValueTests(unittest.IsolatedAsyncioTestCase):
    async def _custom_fields(self, config: dict) -> dict:
        outcomes = await execute(
            config=config,
            context=_context({"dev-1": _device("dev-1")}),
            run=_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        return outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["custom_fields"]

    _VALUES = {"flag": False, "count": 0, "levels": [1, 2], "doc": {"a": 1}}

    async def test_manual_values_keep_their_type(self) -> None:
        specs = {name: {"enabled": True, "value": v} for name, v in self._VALUES.items()}
        got = await self._custom_fields({**get_config(), "attributes": {"custom_fields": specs}})
        self.assertEqual(got, self._VALUES)
        self.assertIs(got["flag"], False)

    async def test_git_values_keep_their_type(self) -> None:
        config = {**get_config(), "mode": "git",
                  "git": {"git_repository_id": 1, "filename_pattern": "*.yaml"}}
        with patch(
            "workflow_steps.set_default_attributes.executor.load_yaml_from_git_source",
            return_value={"devices": {"custom_fields": dict(self._VALUES)}},
        ):
            got = await self._custom_fields(config)
        self.assertEqual(got, self._VALUES)


if __name__ == "__main__":
    unittest.main()


class SetDefaultAttributesAskAtRunTests(unittest.IsolatedAsyncioTestCase):
    """An answer given at run time replaces; a blank one leaves the device; none keeps the
    saved value with the Overwrite switch."""

    _EXISTING = {
        "role": {"id": "old-id", "name": "Old"},
        "tags": ["old"],
        "custom_fields": {"net": "old", "other": "keep"},
    }
    _ATTRIBUTES = {
        "role": {"enabled": True, "value": "Saved", "ask": True},
        "status": {"enabled": True, "value": "Active"},
        "tags": {"enabled": True, "value": ["saved"], "ask": True},
        "custom_fields": {"net": {"enabled": True, "value": "saved", "ask": True}},
    }

    async def _bag(
        self,
        answers: dict | None,
        *,
        overwrite: bool = False,
        attributes: dict | None = None,
        existing: dict | None = None,
        node_id: str = "node-1",
    ) -> dict:
        run = _run()
        run.run_inputs = {} if answers is None else {"node-1": answers}
        outcomes = await execute(
            config={
                **get_config(),
                "overwrite": overwrite,
                "attributes": attributes or self._ATTRIBUTES,
            },
            context=_context(
                {"dev-1": _device("dev-1", nautobot_bag=existing or self._EXISTING)}
            ),
            run=run,
            artifact_service=MagicMock(),
            node_id=node_id,
            device_sessions=MagicMock(),
        )
        return outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]

    async def test_an_answer_replaces_even_with_overwrite_off(self) -> None:
        bag = await self._bag(
            {"role": "New", "tags": ["new"], "custom_fields": {"net": "new"}}
        )
        self.assertEqual(bag["role"], {"name": "New"})  # the old id is gone with the old name
        self.assertEqual(bag["tags"], ["new"])
        self.assertEqual(bag["custom_fields"], {"net": "new", "other": "keep"})
        self.assertEqual(bag["status"], {"name": "Active"})

    async def test_a_blank_answer_leaves_the_device_alone_even_with_overwrite_on(self) -> None:
        bag = await self._bag(
            {"role": None, "tags": [], "custom_fields": {"net": ""}}, overwrite=True
        )
        self.assertEqual(bag["role"], self._EXISTING["role"])
        self.assertEqual(bag["tags"], ["old"])
        self.assertEqual(bag["custom_fields"]["net"], "old")

    async def test_without_answers_the_saved_values_follow_overwrite(self) -> None:
        for overwrite, expected in ((False, ["old"]), (True, ["saved"])):
            with self.subTest(overwrite=overwrite):
                bag = await self._bag(None, overwrite=overwrite)
                self.assertEqual(bag["tags"], expected)

    async def test_a_field_the_node_does_not_ask_cannot_be_set(self) -> None:
        with self.assertLogs(level="WARNING"):
            bag = await self._bag({"status": "Hacked", "custom_fields": {"other": "hacked"}})
        self.assertEqual(bag["status"], {"name": "Active"})
        self.assertEqual(bag["custom_fields"]["other"], "keep")

    async def test_answers_of_another_node_are_not_used(self) -> None:
        bag = await self._bag({"tags": ["new"]}, node_id="node-2")
        self.assertEqual(bag["tags"], ["old"])

    async def test_answers_alone_are_enough_to_do_something(self) -> None:
        bag = await self._bag(
            {"custom_fields": {"flag": False}, "device_type": {"model": "C9300"}},
            attributes={
                "device_type": {"enabled": True, "model": "", "manufacturer": "", "ask": True},
                "custom_fields": {"flag": {"enabled": True, "value": "", "ask": True}},
            },
            existing={"device_type": {"model": "Old", "manufacturer": {"name": "X"}}},
        )
        self.assertEqual(
            bag["device_type"], {"model": "C9300", "manufacturer": {"name": "X"}}
        )
        self.assertIs(bag["custom_fields"]["flag"], False)

    async def test_an_unticked_field_is_not_asked(self) -> None:
        with self.assertLogs(level="WARNING"):
            bag = await self._bag(
                {"role": "New"},
                attributes={"role": {"enabled": False, "value": "", "ask": True}},
            )
        self.assertEqual(bag["role"], self._EXISTING["role"])

    async def test_an_interface_type_answer_replaces_existing_types(self) -> None:
        bag = await self._bag(
            {"interface_type": "virtual"},
            attributes={"interface_type": {"enabled": True, "value": "", "ask": True}},
            existing={"interfaces": [{"name": "e0", "type": "other"}]},
        )
        self.assertEqual(bag["interfaces"], [{"name": "e0", "type": "virtual"}])

    async def test_a_blank_half_of_the_device_type_keeps_the_devices_half(self) -> None:
        existing = {"device_type": {"id": "i", "model": "Old", "manufacturer": {"name": "X"}}}
        attributes = {
            "device_type": {"enabled": True, "model": "M", "manufacturer": "Y", "ask": True}
        }
        cases = (
            ({"model": "", "manufacturer": {"name": "Cisco"}}, "Old", "Cisco"),
            ({"model": "C9300", "manufacturer": {}}, "C9300", "X"),
        )
        for answer, model, manufacturer in cases:
            with self.subTest(answer=answer):
                bag = await self._bag(
                    {"device_type": answer}, attributes=attributes, existing=existing
                )
                self.assertEqual(
                    bag["device_type"],
                    {"model": model, "manufacturer": {"name": manufacturer}},
                )

    async def test_a_wholly_blank_device_type_leaves_the_device_alone(self) -> None:
        existing = {"device_type": {"id": "i", "model": "Old"}}
        bag = await self._bag(
            {"device_type": {"model": "", "manufacturer": {}}},
            attributes={"device_type": {"enabled": True, "model": "M", "ask": True}},
            existing=existing,
            overwrite=True,
        )
        self.assertEqual(bag["device_type"], existing["device_type"])

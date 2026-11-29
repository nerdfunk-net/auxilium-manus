"""Tests for the config-to-attributes executor."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from models.workflow_context import Capability, DeviceContext, DeviceStatus, WorkflowContext
from tests.unit._step_helpers import make_run
from workflow_steps.config_to_attributes.config import get_config
from workflow_steps.config_to_attributes.executor import execute

_BASE_CONFIG = {**get_config()}


def _l3_interfaces(*items: dict) -> dict:
    return {"l3_interfaces": list(items)}


def _parsed_model(
    *,
    l3_interfaces: list[dict] | None = None,
    l2_access_interfaces: list[dict] | None = None,
    l2_trunk_interfaces: list[dict] | None = None,
    port_channels: list[dict] | None = None,
) -> dict:
    return {
        "l3_interfaces": l3_interfaces or [],
        "l2_access_interfaces": l2_access_interfaces or [],
        "l2_trunk_interfaces": l2_trunk_interfaces or [],
        "port_channels": port_channels or [],
    }


def _parsed(*items: dict, source: str = "running") -> dict:
    """A parse-cisco-config entry — always ``{"running": ..., "startup": ...}``,
    with the branch other than ``source`` left ``None``."""
    model = _l3_interfaces(*items)
    return {
        "cisco_config": {
            "running": model if source == "running" else None,
            "startup": model if source == "startup" else None,
        }
    }


def _parsed_full(model: dict, *, source: str = "running") -> dict:
    """Like ``_parsed`` but takes a full parsed-model dict (see ``_parsed_model``)."""
    return {
        "cisco_config": {
            "running": model if source == "running" else None,
            "startup": model if source == "startup" else None,
        }
    }


def _device(
    device_id: str,
    *,
    parsed: dict | None = None,
    nautobot_bag: dict | None = None,
    primary_ip4: str | None = None,
) -> DeviceContext:
    return DeviceContext(
        id=device_id,
        name=device_id,
        hostname=device_id,
        source="list",
        capabilities={Capability.IDENTITY},
        status=DeviceStatus.OK,
        parsed=parsed or {},
        attribute_bags={"nautobot": nautobot_bag} if nautobot_bag is not None else {},
        primary_ip4=primary_ip4,
    )


def _context(devices: dict[str, DeviceContext]) -> WorkflowContext:
    return WorkflowContext(run_id="run-uuid-1", workflow_id="wf-1", devices=devices)


class ConfigToAttributesExecutorTests(unittest.IsolatedAsyncioTestCase):
    async def test_type_mapping_and_status(self) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed(
                {"name": "GigabitEthernet0/1", "children": []},
                {"name": "Ethernet0/0", "children": []},
                {"name": "Loopback0", "children": []},
            ),
        )
        outcomes = await execute(
            config=_BASE_CONFIG,
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        by_name = {i["name"]: i for i in interfaces}
        self.assertEqual(by_name["GigabitEthernet0/1"]["type"], "1000base-t")
        self.assertEqual(by_name["Ethernet0/0"]["type"], "1000base-t")
        self.assertEqual(by_name["Loopback0"]["type"], "virtual")
        for iface in interfaces:
            self.assertEqual(iface["status"], "Active")

    async def test_enabled_false_when_shutdown_in_children(self) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed(
                {"name": "Ethernet0/2", "children": ["description test", "shutdown"]},
                {"name": "Ethernet0/3", "children": ["description test"]},
            ),
        )
        outcomes = await execute(
            config=_BASE_CONFIG,
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        by_name = {i["name"]: i for i in interfaces}
        self.assertFalse(by_name["Ethernet0/2"]["enabled"])
        self.assertTrue(by_name["Ethernet0/3"]["enabled"])

    async def test_primary_and_secondary_ip(self) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed(
                {
                    "name": "Ethernet0/0",
                    "description": "xxx",
                    "ip_address": "192.168.178.120",
                    "mask": "255.255.255.0",
                    "sec_ip_address": "192.168.178.120",
                    "sec_mask": "255.255.255.0",
                    "sec_subnet": "192.168.178.0/24",
                    "children": [],
                },
                {
                    # partial secondary fields -> no secondary IP
                    "name": "Ethernet0/1",
                    "ip_address": "192.168.179.240",
                    "mask": "255.255.255.0",
                    "sec_ip_address": "10.0.0.1",
                    "sec_mask": None,
                    "sec_subnet": None,
                    "children": [],
                },
                {
                    # no ip at all
                    "name": "Ethernet0/2",
                    "children": [],
                },
            ),
        )
        outcomes = await execute(
            config=_BASE_CONFIG,
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        by_name = {i["name"]: i for i in interfaces}

        self.assertEqual(by_name["Ethernet0/0"]["description"], "xxx")
        self.assertEqual(
            by_name["Ethernet0/0"]["ip_addresses"],
            [
                {
                    "address": "192.168.178.120/24",
                    "namespace": "Global",
                },
                {
                    "address": "192.168.178.120/24",
                    "namespace": "Global",
                    "ip_role": "secondary",
                },
            ],
        )
        self.assertEqual(
            by_name["Ethernet0/1"]["ip_addresses"],
            [
                {
                    "address": "192.168.179.240/24",
                    "namespace": "Global",
                }
            ],
        )
        self.assertNotIn("ip_addresses", by_name["Ethernet0/2"])
        self.assertNotIn("description", by_name["Ethernet0/2"])

    async def test_config_source_both_nested_selection(self) -> None:
        device = _device(
            "dev-1",
            parsed={
                "cisco_config": {
                    "running": _l3_interfaces({"name": "Ethernet0/0", "children": []}),
                    "startup": _l3_interfaces({"name": "Ethernet0/1", "children": []}),
                }
            },
        )
        outcomes = await execute(
            config={**_BASE_CONFIG, "config_source": "startup"},
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        self.assertEqual([i["name"] for i in interfaces], ["Ethernet0/1"])

    async def test_config_source_selects_none_branch_when_not_parsed(self) -> None:
        # Upstream parsed running only; this step asks for startup -> the
        # startup branch is None, so the device is skipped (no interfaces).
        device = _device(
            "dev-1",
            parsed=_parsed({"name": "Ethernet0/0", "children": []}, source="running"),
        )
        with self.assertRaises(ValueError):
            await execute(
                config={**_BASE_CONFIG, "config_source": "startup"},
                context=_context({"dev-1": device}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_merge_preserves_other_bag_keys_and_replaces_same_named_interface(self) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed({"name": "Ethernet0/0", "children": []}),
            nautobot_bag={
                "role": {"name": "Network"},
                "interfaces": [{"name": "Ethernet0/0", "type": "other", "status": "Deprecated"}],
            },
        )
        outcomes = await execute(
            config=_BASE_CONFIG,
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        bag = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]
        self.assertEqual(bag["role"], {"name": "Network"})
        self.assertEqual(len(bag["interfaces"]), 1)
        self.assertEqual(bag["interfaces"][0]["status"], "Active")
        self.assertEqual(bag["interfaces"][0]["type"], "1000base-t")

    async def test_noop_when_interfaces_not_selected(self) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed({"name": "Ethernet0/0", "children": []}),
        )
        outcomes = await execute(
            config={**_BASE_CONFIG, "attributes": []},
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        self.assertNotIn("nautobot", outcomes[0].context.devices["dev-1"].attribute_bags)

    async def test_unknown_attribute_group_is_a_config_error(self) -> None:
        # W4-08: ``layer3_interfaces`` was renamed to ``interfaces``; a stale or misspelled group
        # used to be dropped silently and the step passed as a no-op success.
        device = _device(
            "dev-1",
            parsed=_parsed({"name": "Ethernet0/0", "children": []}),
        )
        with self.assertRaisesRegex(ValueError, "layer3_interfaces"):
            await execute(
                config={**_BASE_CONFIG, "attributes": ["interfaces", "layer3_interfaces"]},
                context=_context({"dev-1": device}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_raises_when_no_device_has_parsed_data(self) -> None:
        device = _device("dev-1", parsed={})
        with self.assertRaises(ValueError):
            await execute(
                config=_BASE_CONFIG,
                context=_context({"dev-1": device}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_defaults_apply_when_config_is_empty(self) -> None:
        # A node dropped on the canvas without ever opening its config panel
        # saves an empty (or partial) pluginConfig — defaults must still apply,
        # matching parse-cisco-config's own output_key/config_source fallback.
        device = _device(
            "dev-1",
            parsed=_parsed({"name": "Ethernet0/0", "children": []}),
        )
        outcomes = await execute(
            config={},
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        self.assertEqual([i["name"] for i in interfaces], ["Ethernet0/0"])

    async def test_genie_source_format_builds_interfaces(self) -> None:
        # Trimmed from a real get-pyats-running-config output for "show running-config".
        running_config = {
            "hostname LAB": {},
            "interface Loopback0": {
                "description Loopback": {},
                "ip address 192.168.179.254 255.255.255.255": {},
            },
            "interface Ethernet0/0": {
                "description xxx": {},
                "ip address 192.168.178.120 255.255.255.0 secondary": {},
                "ip address 192.168.178.240 255.255.255.0": {},
            },
            "interface Ethernet0/2": {
                "description test": {},
                "no ip address": {},
                "shutdown": {},
            },
            "interface Ethernet0/1": {
                "switchport access vlan 100": {},
                "switchport mode access": {},
            },
            "interface Ethernet0/3": {
                "channel-group 10 mode active": {},
            },
            "router ospf 100": {"network 192.168.178.240 0.0.0.0 area 0": {}},
        }
        device = _device(
            "dev-1",
            parsed={"cisco_config": {"running": running_config}},
        )
        outcomes = await execute(
            config={**_BASE_CONFIG, "source_format": "genie"},
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        by_name = {i["name"]: i for i in interfaces}

        self.assertEqual(
            set(by_name),
            {"Loopback0", "Ethernet0/0", "Ethernet0/2", "Ethernet0/1", "Ethernet0/3"},
        )

        eth01 = by_name["Ethernet0/1"]
        self.assertEqual(eth01["mode"], "access")
        self.assertEqual(eth01["untagged_vlan"], 100)

        eth03 = by_name["Ethernet0/3"]
        self.assertEqual(eth03["lag"], "Port-channel10")

        self.assertEqual(by_name["Loopback0"]["type"], "virtual")
        self.assertEqual(by_name["Loopback0"]["description"], "Loopback")
        self.assertEqual(
            by_name["Loopback0"]["ip_addresses"],
            [{"address": "192.168.179.254/32", "namespace": "Global"}],
        )

        eth00 = by_name["Ethernet0/0"]
        self.assertEqual(eth00["description"], "xxx")
        self.assertTrue(eth00["enabled"])
        self.assertEqual(
            eth00["ip_addresses"],
            [
                {
                    "address": "192.168.178.120/24",
                    "namespace": "Global",
                    "ip_role": "secondary",
                },
                {
                    "address": "192.168.178.240/24",
                    "namespace": "Global",
                },
            ],
        )

        eth02 = by_name["Ethernet0/2"]
        self.assertFalse(eth02["enabled"])
        self.assertNotIn("ip_addresses", eth02)

    async def test_genie_channel_group_without_mode_suffix_sets_lag(self) -> None:
        running_config = {
            "interface Ethernet0/4": {"channel-group 5": {}},
        }
        device = _device("dev-1", parsed={"cisco_config": {"running": running_config}})
        outcomes = await execute(
            config={**_BASE_CONFIG, "source_format": "genie"},
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        self.assertEqual(interfaces[0]["lag"], "Port-channel5")

    async def test_genie_access_vlan_without_explicit_switchport_mode_line(self) -> None:
        running_config = {
            "interface Ethernet0/5": {"switchport access vlan 200": {}},
        }
        device = _device("dev-1", parsed={"cisco_config": {"running": running_config}})
        outcomes = await execute(
            config={**_BASE_CONFIG, "source_format": "genie"},
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        self.assertEqual(interfaces[0]["mode"], "access")
        self.assertEqual(interfaces[0]["untagged_vlan"], 200)

    async def test_genie_source_format_rejects_startup_config_source(self) -> None:
        device = _device("dev-1", parsed={"cisco_config": {"running": {}}})
        with self.assertRaises(ValueError):
            await execute(
                config={**_BASE_CONFIG, "source_format": "genie", "config_source": "startup"},
                context=_context({"dev-1": device}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_batfish_source_format_builds_interfaces(self) -> None:
        # Trimmed from a real batfish-extract-facts output for one node.
        node_facts = {
            "Interfaces": {
                "Ethernet0/0": {
                    "Active": True,
                    "Admin_Up": True,
                    "All_Prefixes": ["192.168.178.120/24", "192.168.178.240/24"],
                    "Description": "xxx",
                    "MTU": 1500,
                    "Primary_Address": "192.168.178.240/24",
                },
                "Ethernet0/2": {
                    "Active": False,
                    "Admin_Up": False,
                    "All_Prefixes": [],
                    "Description": "test",
                    "MTU": 1500,
                    "Primary_Address": None,
                },
            }
        }
        device = _device(
            "dev-1",
            parsed={"batfish_extract_facts": {"parsed": node_facts, "error": None}},
        )
        outcomes = await execute(
            config={
                **_BASE_CONFIG,
                "source_format": "batfish",
                "parsed_key": "batfish_extract_facts",
            },
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        by_name = {i["name"]: i for i in interfaces}

        eth00 = by_name["Ethernet0/0"]
        self.assertEqual(eth00["status"], "Active")
        self.assertTrue(eth00["enabled"])
        self.assertEqual(eth00["mtu"], 1500)
        self.assertEqual(
            eth00["ip_addresses"],
            [
                {
                    "address": "192.168.178.240/24",
                    "namespace": "Global",
                },
                {
                    "address": "192.168.178.120/24",
                    "namespace": "Global",
                    "ip_role": "secondary",
                },
            ],
        )

        eth02 = by_name["Ethernet0/2"]
        self.assertEqual(eth02["status"], "Active")
        self.assertFalse(eth02["enabled"])
        self.assertNotIn("ip_addresses", eth02)

    async def test_batfish_source_format_rejects_startup_config_source(self) -> None:
        device = _device(
            "dev-1",
            parsed={"batfish_extract_facts": {"parsed": {"Interfaces": {}}, "error": None}},
        )
        with self.assertRaises(ValueError):
            await execute(
                config={
                    **_BASE_CONFIG,
                    "source_format": "batfish",
                    "parsed_key": "batfish_extract_facts",
                    "config_source": "startup",
                },
                context=_context({"dev-1": device}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_batfish_source_format_skips_device_with_error(self) -> None:
        failed_device = _device(
            "dev-1",
            parsed={
                "batfish_extract_facts": {
                    "parsed": None,
                    "error": "no facts found for node 'dev-1' in this Batfish snapshot",
                }
            },
        )
        ok_device = _device(
            "dev-2",
            parsed={
                "batfish_extract_facts": {
                    "parsed": {
                        "Interfaces": {
                            "Ethernet0/0": {"Active": True, "Admin_Up": True},
                        }
                    },
                    "error": None,
                }
            },
        )
        outcomes = await execute(
            config={
                **_BASE_CONFIG,
                "source_format": "batfish",
                "parsed_key": "batfish_extract_facts",
            },
            context=_context({"dev-1": failed_device, "dev-2": ok_device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        by_name = {o.name: o for o in outcomes}
        # the device with no usable data fails alone (C2R-01); the other one is enriched
        self.assertEqual(list(by_name["success"].context.devices), ["dev-2"])
        self.assertIn("nautobot", by_name["success"].context.devices["dev-2"].attribute_bags)
        failed = by_name["failure"].context.devices["dev-1"]
        self.assertNotIn("nautobot", failed.attribute_bags)
        self.assertEqual(failed.errors[-1].code, "no_parsed_data")
        self.assertEqual(failed.errors[-1].failure.kind, "not_found")

    async def test_device_without_parsed_data_fails(self) -> None:
        ok_device = _device(
            "dev-2",
            parsed={
                "batfish_extract_facts": {
                    "parsed": {"Interfaces": {"Ethernet0/0": {"Active": True, "Admin_Up": True}}},
                    "error": None,
                }
            },
        )
        bare_device = _device("dev-1")
        outcomes = await execute(
            config={
                **_BASE_CONFIG,
                "source_format": "batfish",
                "parsed_key": "batfish_extract_facts",
            },
            context=_context({"dev-1": bare_device, "dev-2": ok_device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        by_name = {o.name: o for o in outcomes}
        self.assertEqual(list(by_name["failure"].context.devices), ["dev-1"])

    async def test_non_numeric_access_vlan_does_not_fail_step(self) -> None:
        from workflow_steps.config_to_attributes.batfish_facts import (
            build_interfaces_from_batfish_facts,
        )

        built = build_interfaces_from_batfish_facts(
            {
                "Interfaces": {
                    "Ethernet0/1": {
                        "Active": True,
                        "Admin_Up": True,
                        "Switchport_Mode": "ACCESS",
                        "Access_VLAN": "auto",
                    }
                }
            }
        )
        self.assertEqual(len(built), 1)
        self.assertNotIn("untagged_vlan", built[0])

    async def test_stack_platform_id_uses_first_model(self) -> None:
        from workflow_steps.config_to_attributes.catalyst_details import (
            build_device_fields_from_catalyst_details,
        )

        entry = {"device": {"parsed": {"platform_id": "C9300-24T, C9300-48P"}}}
        fields = build_device_fields_from_catalyst_details(entry, "cisco")
        self.assertEqual(fields["device_type"]["model"], "C9300-24T")

    async def test_cisco_config_parser_l2_access_interfaces(self) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed_full(
                _parsed_model(
                    l2_access_interfaces=[
                        {
                            "name": "Ethernet0/0",
                            "data_vlan": "100",
                            "children": ["switchport access vlan 100"],
                        },
                        {
                            "name": "Ethernet0/3",
                            "data_vlan": "200",
                            "children": ["switchport access vlan 200"],
                        },
                    ],
                )
            ),
        )
        outcomes = await execute(
            config=_BASE_CONFIG,
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        by_name = {i["name"]: i for i in interfaces}
        self.assertEqual(by_name["Ethernet0/0"]["mode"], "access")
        self.assertEqual(by_name["Ethernet0/0"]["untagged_vlan"], 100)
        self.assertEqual(by_name["Ethernet0/3"]["untagged_vlan"], 200)

    async def test_cisco_config_parser_l2_trunk_interfaces_with_vlan_range(self) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed_full(
                _parsed_model(
                    l2_trunk_interfaces=[
                        {
                            "name": "Ethernet0/4",
                            "allowed_vlans": "10,20,30-32",
                            "children": ["switchport trunk allowed vlan 10,20,30-32"],
                        },
                    ],
                )
            ),
        )
        outcomes = await execute(
            config=_BASE_CONFIG,
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        eth04 = interfaces[0]
        self.assertEqual(eth04["mode"], "trunk")
        self.assertEqual(eth04["tagged_vlans"], [10, 20, 30, 31, 32])

    async def test_cisco_config_parser_port_channel_member_bug_mitigation(self) -> None:
        # Reproduces the real "switch" example: Ethernet0/2 is a channel-group-only
        # member with no IP and no switchport command, so cisco_config_parser omits
        # it from l3/l2_access/l2_trunk entirely — the same is true for
        # Port-channel10 itself (no IP, no switchport command on the bundle).
        device = _device(
            "dev-1",
            parsed=_parsed_full(
                _parsed_model(
                    l2_access_interfaces=[
                        {
                            "name": "Ethernet0/0",
                            "data_vlan": "100",
                            "children": ["switchport access vlan 100"],
                        },
                    ],
                    port_channels=[
                        {
                            "name": "Port-channel10",
                            "id": "10",
                            "description": "port-channel 10",
                            "protocol": "lacp",
                            "members": [{"interface": "Ethernet0/2", "mode": "active"}],
                        }
                    ],
                )
            ),
        )
        outcomes = await execute(
            config=_BASE_CONFIG,
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        by_name = {i["name"]: i for i in interfaces}

        self.assertEqual(set(by_name), {"Ethernet0/0", "Ethernet0/2", "Port-channel10"})

        member = by_name["Ethernet0/2"]
        self.assertEqual(member["lag"], "Port-channel10")
        self.assertTrue(member["enabled"])
        self.assertEqual(member["status"], "Active")
        self.assertEqual(member["type"], "1000base-t")

        port_channel = by_name["Port-channel10"]
        self.assertEqual(port_channel["type"], "lag")
        self.assertEqual(port_channel["description"], "port-channel 10")
        self.assertTrue(port_channel["enabled"])

        # Unrelated l2_access interface is untouched.
        self.assertNotIn("lag", by_name["Ethernet0/0"])

    async def test_cisco_config_parser_port_channel_member_with_real_l3_config(self) -> None:
        # A member interface that also has real L3 config (LAB example's
        # Ethernet0/2, a member of Port-channel11) must keep its existing data
        # and just get lag merged on top, not be clobbered by a stub.
        device = _device(
            "dev-1",
            parsed=_parsed_full(
                _parsed_model(
                    l3_interfaces=[
                        {
                            "name": "Ethernet0/2",
                            "description": "portchannel",
                            "children": ["description portchannel", "shutdown"],
                        },
                    ],
                    port_channels=[
                        {
                            "name": "Port-channel11",
                            "id": "11",
                            "description": "port-channel 11",
                            "members": [{"interface": "Ethernet0/2", "mode": "active"}],
                        }
                    ],
                )
            ),
        )
        outcomes = await execute(
            config=_BASE_CONFIG,
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        by_name = {i["name"]: i for i in interfaces}

        eth02 = by_name["Ethernet0/2"]
        self.assertEqual(eth02["description"], "portchannel")
        self.assertFalse(eth02["enabled"])  # preserved from real l3 data, not stub default
        self.assertEqual(eth02["lag"], "Port-channel11")

    async def test_cisco_config_parser_port_channel_falls_back_to_id_when_name_missing(
        self,
    ) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed_full(
                _parsed_model(
                    port_channels=[
                        {"id": "7", "members": [{"interface": "Ethernet0/9", "mode": "on"}]}
                    ],
                )
            ),
        )
        outcomes = await execute(
            config=_BASE_CONFIG,
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        by_name = {i["name"]: i for i in interfaces}
        self.assertIn("Port-channel7", by_name)
        self.assertEqual(by_name["Ethernet0/9"]["lag"], "Port-channel7")

    async def test_invalid_source_format_raises(self) -> None:
        device = _device("dev-1", parsed=_parsed({"name": "Ethernet0/0", "children": []}))
        with self.assertRaises(ValueError):
            await execute(
                config={**_BASE_CONFIG, "source_format": "bogus"},
                context=_context({"dev-1": device}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_capability_attributes_set(self) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed({"name": "Ethernet0/0", "children": []}),
        )
        outcomes = await execute(
            config=_BASE_CONFIG,
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        self.assertIn(Capability.ATTRIBUTES, outcomes[0].context.devices["dev-1"].capabilities)


class PrimaryIpv4SelectionTests(unittest.IsolatedAsyncioTestCase):
    def _iface(self, name: str, ip: str, mask: str = "255.255.255.0") -> dict:
        return {"name": name, "ip_address": ip, "mask": mask, "children": []}

    async def test_management_interface_selected_first(self) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed(
                self._iface("Mgmt0", "10.0.0.1"),
                self._iface("Loopback0", "1.1.1.1"),
            ),
        )
        outcomes = await execute(
            config={**_BASE_CONFIG, "update_primary_ipv4": True},
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        by_name = {i["name"]: i for i in interfaces}
        self.assertTrue(by_name["Mgmt0"]["ip_addresses"][0]["is_primary"])
        self.assertNotIn("is_primary", by_name["Loopback0"]["ip_addresses"][0])

    async def test_loopback_highest_selected_when_no_management(self) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed(
                self._iface("Loopback0", "1.1.1.1"),
                self._iface("Loopback100", "2.2.2.2"),
            ),
        )
        outcomes = await execute(
            config={**_BASE_CONFIG, "update_primary_ipv4": True},
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        by_name = {i["name"]: i for i in interfaces}
        self.assertTrue(by_name["Loopback100"]["ip_addresses"][0]["is_primary"])
        self.assertNotIn("is_primary", by_name["Loopback0"]["ip_addresses"][0])

    async def test_loopback_lowest_selected_when_priority_reordered(self) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed(
                self._iface("Loopback0", "1.1.1.1"),
                self._iface("Loopback100", "2.2.2.2"),
            ),
        )
        outcomes = await execute(
            config={
                **_BASE_CONFIG,
                "update_primary_ipv4": True,
                "primary_ipv4_priority": [
                    "loopback_lowest",
                    "loopback_highest",
                    "management_interface",
                    "custom_interface",
                    "login_ip_interface",
                ],
            },
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        by_name = {i["name"]: i for i in interfaces}
        self.assertTrue(by_name["Loopback0"]["ip_addresses"][0]["is_primary"])
        self.assertNotIn("is_primary", by_name["Loopback100"]["ip_addresses"][0])

    async def test_custom_interface_regex_selected(self) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed(
                self._iface("Vlan1", "192.168.1.1"),
                self._iface("Vlan2", "192.168.2.1"),
            ),
        )
        outcomes = await execute(
            config={
                **_BASE_CONFIG,
                "update_primary_ipv4": True,
                "primary_ipv4_priority": [
                    "custom_interface",
                    "management_interface",
                    "loopback_highest",
                    "loopback_lowest",
                    "login_ip_interface",
                ],
                "primary_ipv4_custom_pattern": r"^Vlan1$",
            },
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        by_name = {i["name"]: i for i in interfaces}
        self.assertTrue(by_name["Vlan1"]["ip_addresses"][0]["is_primary"])
        self.assertNotIn("is_primary", by_name["Vlan2"]["ip_addresses"][0])

    async def test_custom_pattern_runs_in_the_isolated_worker_on_interface_names(self) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed(
                self._iface("Vlan1", "192.168.1.1"), self._iface("Vlan2", "192.168.2.1")
            ),
        )
        from workflow_steps.common.regex_search import match_any

        with patch(
            "workflow_steps.config_to_attributes.primary_ipv4.match_any", wraps=match_any
        ) as spy:
            await execute(
                config={
                    **_BASE_CONFIG,
                    "update_primary_ipv4": True,
                    "primary_ipv4_priority": [
                        "custom_interface",
                        "management_interface",
                        "loopback_highest",
                        "loopback_lowest",
                        "login_ip_interface",
                    ],
                    "primary_ipv4_custom_pattern": r"^vlan2$",
                },
                context=_context({"dev-1": device}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

        (names, patterns), kwargs = spy.call_args
        self.assertEqual((names, patterns), (["Vlan1", "Vlan2"], [r"^vlan2$"]))
        self.assertIs(kwargs["ignore_case"], True)

    async def test_an_interface_without_a_text_name_is_skipped_by_the_custom_pattern(self) -> None:
        from workflow_steps.config_to_attributes.primary_ipv4 import select_primary_ipv4

        interfaces = [
            {"name": None, "ip_addresses": [{"address": "10.0.0.9/32"}]},
            {"ip_addresses": [{"address": "10.0.0.8/32"}]},
            {"name": "Vlan1", "ip_addresses": [{"address": "10.0.0.1/24"}]},
        ]
        match = await select_primary_ipv4(interfaces, ["custom_interface"], "vlan")
        self.assertEqual(match, ("Vlan1", "10.0.0.1/24"))

    async def test_a_catastrophic_custom_pattern_stops_the_step_instead_of_guessing(self) -> None:
        from workflow_steps.common.regex_search import RegexStoppedError

        device = _device("dev-1", parsed=_parsed(self._iface("a" * 40 + "!", "192.168.1.1")))
        with self.assertRaises(RegexStoppedError):
            await execute(
                config={
                    **_BASE_CONFIG,
                    "update_primary_ipv4": True,
                    "primary_ipv4_priority": [
                        "custom_interface",
                        "management_interface",
                        "loopback_highest",
                        "loopback_lowest",
                        "login_ip_interface",
                    ],
                    "primary_ipv4_custom_pattern": r"(a+)+$",
                },
                context=_context({"dev-1": device}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_no_strategy_matches_routes_to_failure(self) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed(self._iface("Ethernet0/0", "10.0.0.5")),
        )
        outcomes = await execute(
            config={**_BASE_CONFIG, "update_primary_ipv4": True},
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        self.assertEqual(outcomes[0].name, "success")
        self.assertNotIn("dev-1", outcomes[0].context.devices)
        self.assertEqual(outcomes[1].name, "failure")
        failed = outcomes[1].context.devices["dev-1"]
        self.assertEqual(failed.status, DeviceStatus.FAILED)
        self.assertEqual(failed.errors[0].code, "primary_ipv4_not_found")
        self.assertEqual(failed.errors[0].failure.kind, "not_found")
        # Interfaces are still written even though primary selection failed.
        self.assertIn("nautobot", failed.attribute_bags)

    async def test_invalid_priority_raises(self) -> None:
        device = _device("dev-1", parsed=_parsed(self._iface("Ethernet0/0", "10.0.0.5")))
        with self.assertRaises(ValueError):
            await execute(
                config={
                    **_BASE_CONFIG,
                    "update_primary_ipv4": True,
                    "primary_ipv4_priority": ["management_interface", "loopback_highest"],
                },
                context=_context({"dev-1": device}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    def test_a_saved_four_strategy_order_gets_the_login_ip_last(self) -> None:
        from workflow_steps.config_to_attributes.primary_ipv4 import upgrade_priority

        self.assertEqual(
            upgrade_priority(
                ["custom_interface", "management_interface", "loopback_highest", "loopback_lowest"]
            ),
            [
                "custom_interface",
                "management_interface",
                "loopback_highest",
                "loopback_lowest",
                "login_ip_interface",
            ],
        )
        five = get_config()["primary_ipv4_priority"]
        self.assertEqual(upgrade_priority(five), five)
        broken = ["management_interface", "loopback_highest", "loopback_lowest", "bogus"]
        self.assertEqual(upgrade_priority(broken), broken)

    async def test_a_saved_four_strategy_order_still_runs_in_its_order(self) -> None:
        # Custom first, as saved before login_ip_interface existed: it must still win.
        device = _device(
            "dev-1",
            parsed=_parsed(self._iface("Vlan1", "192.168.1.1"), self._iface("Mgmt0", "10.0.0.1")),
            primary_ip4="10.0.0.1",
        )
        outcomes = await execute(
            config={
                **_BASE_CONFIG,
                "update_primary_ipv4": True,
                "primary_ipv4_priority": [
                    "custom_interface",
                    "management_interface",
                    "loopback_highest",
                    "loopback_lowest",
                ],
                "primary_ipv4_custom_pattern": "^Vlan1$",
            },
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        self.assertEqual(self._primary_names(outcomes), ["Vlan1"])

    async def test_a_list_with_an_extra_strategy_is_rejected(self) -> None:
        device = _device("dev-1", parsed=_parsed(self._iface("Ethernet0/0", "10.0.0.5")))
        with self.assertRaises(ValueError):
            await execute(
                config={
                    **_BASE_CONFIG,
                    "update_primary_ipv4": True,
                    "primary_ipv4_priority": [*get_config()["primary_ipv4_priority"], "bogus"],
                },
                context=_context({"dev-1": device}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    def test_the_default_puts_the_login_ip_fourth_and_custom_last(self) -> None:
        self.assertEqual(
            get_config()["primary_ipv4_priority"],
            [
                "management_interface",
                "loopback_highest",
                "loopback_lowest",
                "login_ip_interface",
                "custom_interface",
            ],
        )

    async def _run_login_ip(self, device: DeviceContext, priority: list[str] | None = None) -> list:
        config = {**_BASE_CONFIG, "update_primary_ipv4": True}
        if priority is not None:
            config["primary_ipv4_priority"] = priority
        return await execute(
            config=config,
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )

    _LOGIN_FIRST = [
        "login_ip_interface",
        "management_interface",
        "loopback_highest",
        "loopback_lowest",
        "custom_interface",
    ]

    def _login_device(self, *, hostname: str, primary_ip4: str | None) -> DeviceContext:
        device = _device(
            "dev-1",
            parsed=_parsed(
                self._iface("Loopback0", "192.168.179.254", "255.255.255.255"),
                self._iface("Ethernet0/0.100", "192.168.178.240"),
                self._iface("Ethernet0/1", "192.168.179.240"),
            ),
            primary_ip4=primary_ip4,
        )
        return device.model_copy(update={"hostname": hostname})

    def _primary_names(self, outcomes: list) -> list[str]:
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        return [
            i["name"]
            for i in interfaces
            for entry in i.get("ip_addresses", [])
            if entry.get("is_primary")
        ]

    async def test_the_interface_of_the_login_ip_wins_when_it_comes_first(self) -> None:
        # Run 664 of Onboarding: the user typed 192.168.178.240, which sits on a
        # sub-interface; Loopback0 must not win.
        device = self._login_device(hostname="192.168.178.240", primary_ip4="192.168.178.240")
        outcomes = await self._run_login_ip(device, self._LOGIN_FIRST)
        self.assertEqual(self._primary_names(outcomes), ["Ethernet0/0.100"])

    async def test_the_default_order_still_prefers_a_loopback(self) -> None:
        device = self._login_device(hostname="192.168.178.240", primary_ip4="192.168.178.240")
        outcomes = await self._run_login_ip(device)
        self.assertEqual(self._primary_names(outcomes), ["Loopback0"])

    async def test_primary_ip4_is_the_login_ip_before_the_hostname_like_ssh(self) -> None:
        # Every SSH step connects to bare_hostname(primary_ip4, hostname).
        device = self._login_device(hostname="192.168.179.240", primary_ip4="192.168.178.240/24")
        outcomes = await self._run_login_ip(device, self._LOGIN_FIRST)
        self.assertEqual(self._primary_names(outcomes), ["Ethernet0/0.100"])

    async def test_the_hostname_is_the_login_ip_without_a_primary_ip4(self) -> None:
        device = self._login_device(hostname="192.168.179.240", primary_ip4=None)
        outcomes = await self._run_login_ip(device, self._LOGIN_FIRST)
        self.assertEqual(self._primary_names(outcomes), ["Ethernet0/1"])

    async def test_a_login_ip_on_no_interface_falls_through_to_the_next_strategy(self) -> None:
        device = self._login_device(hostname="10.9.9.9", primary_ip4="10.9.9.9")
        outcomes = await self._run_login_ip(device, self._LOGIN_FIRST)
        self.assertEqual(self._primary_names(outcomes), ["Loopback0"])

    async def test_no_login_ip_falls_through_to_the_next_strategy(self) -> None:
        device = self._login_device(hostname="lab", primary_ip4=None)
        outcomes = await self._run_login_ip(device, self._LOGIN_FIRST)
        self.assertEqual(self._primary_names(outcomes), ["Loopback0"])

    async def test_the_login_ip_may_be_a_secondary_address(self) -> None:
        from workflow_steps.config_to_attributes.primary_ipv4 import select_primary_ipv4

        interfaces = [
            {"name": "Loopback0", "ip_addresses": [{"address": "1.1.1.1/32"}]},
            {
                "name": "Ethernet0/0.100",
                "ip_addresses": [
                    {"address": "192.168.178.240/24"},
                    {"address": "192.168.178.120/24", "ip_role": "secondary"},
                ],
            },
        ]
        match = await select_primary_ipv4(
            interfaces, ["login_ip_interface"], "", login_ip="192.168.178.120"
        )
        self.assertEqual(match, ("Ethernet0/0.100", "192.168.178.120/24"))

    def test_login_ipv4_follows_the_ssh_host(self) -> None:
        from workflow_steps.config_to_attributes.primary_ipv4 import login_ipv4

        def dev(hostname: str, primary: str | None) -> DeviceContext:
            return _device("d", primary_ip4=primary).model_copy(update={"hostname": hostname})

        self.assertEqual(login_ipv4(dev("10.0.0.1", "10.0.0.2/24")), "10.0.0.2")
        self.assertEqual(login_ipv4(dev("10.0.0.1", None)), "10.0.0.1")
        self.assertIsNone(login_ipv4(dev("sw1", None)))
        # SSH would connect to primary_ip4 here, which is no IPv4: no guess from hostname.
        self.assertIsNone(login_ipv4(dev("10.0.0.1", "not-an-ip")))
        self.assertIsNone(login_ipv4(dev("2001:db8::1", None)))

    def test_addresses_are_compared_as_addresses(self) -> None:
        from workflow_steps.config_to_attributes.primary_ipv4 import (
            device_primary_ip_present,
            find_interface_for_ip,
        )

        interfaces = [
            {"name": "Vlan6", "ip_addresses": [{"address": "2001:0db8:0:0:0:0:0:1/64"}]},
            {"name": "Vlan9", "ip_addresses": [{"address": "2001:db8::1/64"}]},
        ]
        self.assertEqual(
            find_interface_for_ip(interfaces, "2001:db8::1"),
            ("Vlan6", "2001:0db8:0:0:0:0:0:1/64"),
        )
        self.assertTrue(device_primary_ip_present(interfaces, "2001:DB8::1/128"))
        self.assertIsNone(find_interface_for_ip(interfaces, "2001:db8::2"))

    async def test_invalid_custom_pattern_raises(self) -> None:
        device = _device("dev-1", parsed=_parsed(self._iface("Ethernet0/0", "10.0.0.5")))
        with self.assertRaises(ValueError):
            await execute(
                config={
                    **_BASE_CONFIG,
                    "update_primary_ipv4": True,
                    "primary_ipv4_custom_pattern": "[unclosed",
                },
                context=_context({"dev-1": device}),
                run=make_run(),
                artifact_service=MagicMock(),
                node_id="node-1",
                device_sessions=MagicMock(),
            )

    async def test_checkbox_off_preserves_existing_primary_when_present(self) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed(
                self._iface("Mgmt0", "10.0.0.1"),
                self._iface("Loopback0", "1.1.1.1"),
            ),
            primary_ip4="1.1.1.1/32",
        )
        outcomes = await execute(
            config=_BASE_CONFIG,
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        self.assertEqual(outcomes[0].name, "success")
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        by_name = {i["name"]: i for i in interfaces}
        self.assertTrue(by_name["Loopback0"]["ip_addresses"][0]["is_primary"])
        self.assertNotIn("is_primary", by_name["Mgmt0"]["ip_addresses"][0])

    async def test_checkbox_off_routes_to_failure_when_primary_missing(self) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed(self._iface("Mgmt0", "10.0.0.1")),
            primary_ip4="9.9.9.9",
        )
        outcomes = await execute(
            config=_BASE_CONFIG,
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        self.assertEqual(outcomes[1].name, "failure")
        failed = outcomes[1].context.devices["dev-1"]
        self.assertEqual(failed.status, DeviceStatus.FAILED)
        self.assertEqual(failed.errors[0].code, "primary_ipv4_not_found")
        self.assertEqual(failed.errors[0].failure.kind, "not_found")

    async def test_checkbox_off_no_known_primary_passes_through_unmarked(self) -> None:
        device = _device(
            "dev-1",
            parsed=_parsed(self._iface("Mgmt0", "10.0.0.1")),
        )
        outcomes = await execute(
            config=_BASE_CONFIG,
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        self.assertEqual(outcomes[0].name, "success")
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        self.assertNotIn("is_primary", interfaces[0]["ip_addresses"][0])


class RedundancyNotesTests(unittest.IsolatedAsyncioTestCase):
    async def _summary(
        self, source_format: str, parsed: dict, key: str = "cisco_config"
    ) -> str | None:
        device = _device("dev-1", parsed={key: parsed})
        outcomes = await execute(
            config={**_BASE_CONFIG, "source_format": source_format, "parsed_key": key},
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        return outcomes[0].summary

    async def test_genie_vrrp_address_family_is_reported(self) -> None:
        running = {
            "interface Vlan30": {
                "ip address 10.30.0.2 255.255.255.0": {},
                "vrrp 3 address-family ipv4": {"address 10.30.0.1 primary": {}},
            }
        }
        summary = await self._summary("genie", {"running": running})
        self.assertIn("Vlan30", summary)
        self.assertIn("VRRP", summary)

    async def test_no_summary_when_everything_was_read(self) -> None:
        running = {"interface Vlan30": {"ip address 10.30.0.2 255.255.255.0": {}}}
        self.assertIsNone(await self._summary("genie", {"running": running}))

    async def test_batfish_group_ids_without_details_are_reported(self) -> None:
        node = {
            "Interfaces": {
                "Vlan200": {
                    "Admin_Up": True,
                    "Primary_Address": "10.0.0.2/24",
                    "All_Prefixes": ["10.0.0.2/24"],
                    "HSRP_Groups": ["0"],
                }
            },
            "HSRP_Details_Error": "hsrpProperties failed: batfish down",
        }
        summary = await self._summary(
            "batfish", {"parsed": node, "error": None}, key="batfish_extract_facts"
        )
        self.assertIn("Vlan200", summary)
        self.assertIn("batfish down", summary)


class NestedParsedKeyTests(unittest.IsolatedAsyncioTestCase):
    """W7-12: Get & Parse Config and Extract Facts write ``parsed[<node id>][<output_key>]``."""

    async def _summary(self, source_format: str, parsed: dict, parsed_key: str):
        device = _device("dev-1", parsed=parsed)
        outcomes = await execute(
            config={**_BASE_CONFIG, "source_format": source_format, "parsed_key": parsed_key},
            context=_context({"dev-1": device}),
            run=make_run(),
            artifact_service=MagicMock(),
            node_id="node-1",
            device_sessions=MagicMock(),
        )
        return outcomes

    async def test_genie_entry_is_found_under_node_id_dot_output_key(self) -> None:
        running = {"interface Vlan30": {"ip address 10.30.0.2 255.255.255.0": {}}}
        parsed = {"get-pyats-1": {"pyats_config": {"running": running}}}
        outcomes = await self._summary("genie", parsed, "get-pyats-1.pyats_config")
        self.assertEqual([o.name for o in outcomes], ["success"])
        interfaces = outcomes[0].context.devices["dev-1"].attribute_bags["nautobot"]["interfaces"]
        self.assertEqual([i["name"] for i in interfaces], ["Vlan30"])

    async def test_batfish_entry_is_found_under_node_id_dot_output_key(self) -> None:
        node = {
            "Interfaces": {
                "Vlan200": {
                    "Admin_Up": True,
                    "Primary_Address": "10.0.0.2/24",
                    "All_Prefixes": ["10.0.0.2/24"],
                }
            }
        }
        parsed = {"extract-1": {"batfish_extract_facts": {"parsed": node, "error": None}}}
        outcomes = await self._summary("batfish", parsed, "extract-1.batfish_extract_facts")
        self.assertEqual([o.name for o in outcomes], ["success"])

    async def test_a_nested_entry_is_not_found_under_the_bare_output_key(self) -> None:
        running = {"interface Vlan30": {"ip address 10.30.0.2 255.255.255.0": {}}}
        with self.assertRaisesRegex(ValueError, "no parsed config with usable data"):
            await self._summary(
                "genie", {"get-pyats-1": {"pyats_config": {"running": running}}}, "pyats_config"
            )


if __name__ == "__main__":
    unittest.main()

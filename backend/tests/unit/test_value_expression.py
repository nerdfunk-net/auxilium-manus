"""Tests for update-nautobot-device field value expressions."""

from __future__ import annotations

import unittest

from models.workflow_context import Capability, DeviceContext, DeviceStatus
from services.nautobot.devices.types import AddDeviceRequest
from workflow_steps.common.value_expression import (
    build_resolved_update_data,
    config_has_enabled_update_fields,
    extract_update_fields_from_nautobot_bag,
    normalize_field_spec,
    resolve_update_field_expression,
)


def _device(**kwargs: object) -> DeviceContext:
    defaults = {
        "id": "dev-1",
        "name": "router-1",
        "hostname": "router-1",
        "attribute_bags": {},
        "capabilities": {Capability.IDENTITY},
        "status": DeviceStatus.OK,
    }
    defaults.update(kwargs)
    return DeviceContext(**defaults)  # type: ignore[arg-type]


class UpdateFieldExpressionTests(unittest.TestCase):
    def test_normalize_field_spec_from_new_format(self) -> None:
        enabled, value = normalize_field_spec({"enabled": True, "value": "cityA"})
        self.assertTrue(enabled)
        self.assertEqual(value, "cityA")

    def test_normalize_field_spec_from_legacy_string(self) -> None:
        enabled, value = normalize_field_spec("cityA")
        self.assertTrue(enabled)
        self.assertEqual(value, "cityA")

    def test_fixed_value(self) -> None:
        device = _device()
        self.assertEqual(
            resolve_update_field_expression(
                device=device,
                field_key="location",
                raw_value="cityA",
                reveal_secrets=False,
            ),
            "cityA",
        )

    def test_nautobot_origin_resolves_from_bag(self) -> None:
        device = _device(
            attribute_bags={"nautobot": {"location": {"name": "office-a", "id": "loc-1"}}},
        )
        self.assertEqual(
            resolve_update_field_expression(
                device=device,
                field_key="location",
                raw_value="{nautobot.origin}",
                reveal_secrets=False,
            ),
            "office-a",
        )

    def test_nautobot_origin_forms_and_near_misses(self) -> None:
        device = _device(
            attribute_bags={
                "nautobot": {
                    "location": {"name": "office-a"},
                    "originx": "no",
                    "origin": {"x": "y"},
                }
            },
        )

        def resolve(raw: str, field: str = "location") -> str | None:
            return resolve_update_field_expression(
                device=device, field_key=field, raw_value=raw, reveal_secrets=False
            )

        self.assertEqual(resolve("{ nautobot.origin }"), "office-a")
        self.assertEqual(resolve("{nautobot.origin | default('x')}"), "office-a")
        self.assertEqual(resolve("{nautobot.origin}", field="serial"), None)
        self.assertEqual(resolve("{nautobot.origin | default('x')}", field="serial"), "x")
        # a longer name is an ordinary attribute path, not the origin shortcut
        self.assertEqual(resolve("{nautobot.originx}"), "no")
        self.assertEqual(resolve("{nautobot.origin.x}"), "y")

    def test_path_expression(self) -> None:
        device = _device(attribute_bags={"custom": {"site": "lab-7"}})
        self.assertEqual(
            resolve_update_field_expression(
                device=device,
                field_key="location",
                raw_value="{custom.site}",
                reveal_secrets=False,
            ),
            "lab-7",
        )

    def test_path_expression_with_default(self) -> None:
        device = _device()
        self.assertEqual(
            resolve_update_field_expression(
                device=device,
                field_key="location",
                raw_value="{custom.site | default('fallback')}",
                reveal_secrets=False,
            ),
            "fallback",
        )

    def test_build_resolved_update_data_only_includes_enabled_fields(self) -> None:
        device = _device(
            attribute_bags={
                "nautobot": {"location": {"name": "office-a"}},
                "custom": {"site": "ignored"},
            },
        )
        payload = build_resolved_update_data(
            device=device,
            raw_fields={
                "location": {"enabled": True, "value": "{nautobot.origin}"},
                "serial": {"enabled": False, "value": "SN123"},
                "status": {"enabled": True, "value": "active"},
            },
        )
        self.assertEqual(payload, {"location": "office-a", "status": "active"})

    def test_config_has_enabled_update_fields(self) -> None:
        self.assertTrue(
            config_has_enabled_update_fields(
                {"location": {"enabled": True, "value": "{nautobot.origin}"}}
            )
        )
        self.assertFalse(
            config_has_enabled_update_fields({"location": {"enabled": False, "value": "cityA"}})
        )



class ListCustomFieldTests(unittest.TestCase):
    """A multi-select custom field is a list all the way to the Nautobot payload."""

    def _bag_device(self, value: object) -> DeviceContext:
        return _device(attribute_bags={"nautobot": {"custom_fields": {"zones": value}}})

    def _resolve(self, device: DeviceContext, expression: str) -> dict:
        return build_resolved_update_data(
            device=device,
            raw_fields={"custom_fields": {"zones": {"enabled": True, "value": expression}}},
        )

    def test_the_bag_extraction_keeps_a_list(self) -> None:
        extracted = extract_update_fields_from_nautobot_bag(
            {"custom_fields": {"zones": ["dmz", "lan"], "empty": [], "blank": " ", "site": "a"}}
        )
        self.assertEqual(extracted["custom_fields"], {"zones": ["dmz", "lan"], "site": "a"})

    def test_nautobot_origin_passes_the_list_through(self) -> None:
        data = self._resolve(self._bag_device(["dmz", "lan"]), "{nautobot.origin}")
        self.assertEqual(data["custom_fields"], {"zones": ["dmz", "lan"]})

    def test_an_empty_list_falls_back_to_the_default(self) -> None:
        data = self._resolve(self._bag_device([]), "{nautobot.origin | default('lan')}")
        self.assertEqual(data["custom_fields"], {"zones": "lan"})

    def test_a_fixed_value_wins_over_a_list_in_the_bag(self) -> None:
        data = self._resolve(self._bag_device(["dmz"]), "lan")
        self.assertEqual(data["custom_fields"], {"zones": "lan"})

    def test_the_add_device_request_accepts_a_list(self) -> None:
        request = AddDeviceRequest.model_validate(
            {
                "name": "r1",
                "role": "r",
                "status": "s",
                "location": "l",
                "device_type": "d",
                "custom_fields": {"zones": ["dmz"], "site": "a"},
            }
        )
        self.assertEqual(request.custom_fields, {"zones": ["dmz"], "site": "a"})



class NativeCustomFieldValueTests(unittest.TestCase):
    """Boolean, integer and JSON values are written with the type they have."""

    _NATIVE = {"flag": False, "count": 0, "levels": [1, 2], "rules": [{"level": "warn"}],
               "doc": {"a": 1}}

    def _resolve(self, bag_fields: dict, name: str, expression: str) -> dict:
        return build_resolved_update_data(
            device=_device(attribute_bags={"nautobot": {"custom_fields": bag_fields}}),
            raw_fields={"custom_fields": {name: {"enabled": True, "value": expression}}},
        )

    def test_the_bag_extraction_changes_no_type(self) -> None:
        extracted = extract_update_fields_from_nautobot_bag({"custom_fields": dict(self._NATIVE)})
        self.assertEqual(extracted["custom_fields"], self._NATIVE)

    def test_nautobot_origin_changes_no_type(self) -> None:
        for name, value in self._NATIVE.items():
            with self.subTest(name=name):
                data = self._resolve(dict(self._NATIVE), name, "{nautobot.origin}")
                self.assertEqual(data["custom_fields"], {name: value})
                self.assertIs(type(data["custom_fields"][name]), type(value))

    def test_the_add_device_request_accepts_native_values(self) -> None:
        request = AddDeviceRequest.model_validate(
            {"name": "r1", "role": "r", "status": "s", "location": "l", "device_type": "d",
             "custom_fields": dict(self._NATIVE)}
        )
        self.assertEqual(request.custom_fields, self._NATIVE)
        self.assertIs(request.custom_fields["flag"], False)

    def test_a_sealed_secret_is_refused_on_every_path(self) -> None:
        sealed = {"__am_sealed__": True, "ct": "ciphertext"}
        for value in (sealed, [sealed], {"nested": [sealed]}):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "secret"):
                    extract_update_fields_from_nautobot_bag({"custom_fields": {"x": value}})
                with self.assertRaisesRegex(ValueError, "secret"):
                    self._resolve({"x": value}, "x", "{nautobot.origin}")

    def test_a_custom_field_path_keeps_its_list_even_with_one_item(self) -> None:
        for value in (["dmz"], ["dmz", "lan"]):
            with self.subTest(value=value):
                data = self._resolve({"zones": value}, "other", "{nautobot.custom_fields.zones}")
                self.assertEqual(data["custom_fields"], {"other": value})

    def test_a_list_from_any_other_path_fails_instead_of_vanishing(self) -> None:
        device = _device(attribute_bags={"custom": {"zones": ["dmz", "lan"]}})
        raw = {"custom_fields": {"zones": {"enabled": True, "value": "{custom.zones}"}}}
        with self.assertRaisesRegex(ValueError, "list"):
            build_resolved_update_data(device=device, raw_fields=raw)
        raw["custom_fields"]["zones"]["value"] = "{custom.zones | default('lan')}"
        data = build_resolved_update_data(device=device, raw_fields=raw)
        self.assertEqual(data["custom_fields"], {"zones": "lan"})


if __name__ == "__main__":
    unittest.main()

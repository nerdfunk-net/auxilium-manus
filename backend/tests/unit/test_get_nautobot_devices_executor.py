"""get-nautobot-devices: how a step turns its configuration into devices.

A step with a selected saved inventory resolves that inventory *live* at run time
(the same code path as an inventory chosen from a run parameter), so editing the
saved inventory changes what the next run targets. Only a step without an
inventory id — an ad-hoc filter or device list — uses the copy in its own config.
"""

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from models.sources_nautobot import DeviceInfo
from models.workflow_context import WorkflowContext
from services.sources.nautobot.evaluator import InventoryEvaluationError
from workflow_steps.get_nautobot_devices import executor as mod

_TREE = {
    "id": "root",
    "logic": "OR",
    "negate": False,
    "items": [{"id": "1", "field": "name", "operator": "equals", "value": "OLD-SNAPSHOT"}],
}


def _dev(did: str) -> DeviceInfo:
    return DeviceInfo(id=did, name=did, primary_ip4="10.0.0.1/24")


def _config(**overrides) -> dict:
    cfg = {"nautobot_source_id": "src-1", "inventory_type": "filter"}
    cfg.update(overrides)
    return cfg


def _source_service(**returns) -> MagicMock:
    service = MagicMock()
    service.resolve_saved_inventory_devices_by_id = AsyncMock(
        return_value=returns.get("saved", [_dev("live-1"), _dev("live-2")])
    )
    service.preview_inventory = AsyncMock(return_value=(returns.get("filter", [_dev("snap")]), 1))
    service.resolve_devices_by_ids = AsyncMock(return_value=returns.get("static", [_dev("st")]))
    return service


async def _run(
    config: dict, service: MagicMock, *, run_inputs=None, username: str | None = "alice"
):
    outcome = await _run_outcome(config, service, run_inputs=run_inputs, username=username)
    return outcome.context


async def _run_outcome(
    config: dict, service: MagicMock, *, run_inputs=None, username: str | None = "alice"
):
    run = MagicMock(id=5, triggered_by_id=7, run_inputs=run_inputs or {})
    with (
        patch("workflow_steps.common.run_session.object_session", return_value=MagicMock()),
        patch.object(mod, "resolve_nautobot_credentials", return_value=MagicMock()),
        patch.object(mod, "acting_username", return_value=username),
        patch.object(mod.service_factory, "build_nautobot_source_service", return_value=service),
    ):
        outcomes = await mod.execute(
            config=config,
            context=WorkflowContext(run_id="r", workflow_id="w"),
            run=run,
            artifact_service=MagicMock(),
            node_id="n1",
            device_sessions=MagicMock(),
        )
    return outcomes[0]


class SelectedInventoryIsResolvedLiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_fixed_inventory_id_resolves_the_saved_inventory_not_the_copy(self) -> None:
        service = _source_service()
        config = _config(inventory_id=42, inventory_name="LAB", device_filter=_TREE)

        context = await _run(config, service)

        service.resolve_saved_inventory_devices_by_id.assert_awaited_once_with(42, "alice")
        service.preview_inventory.assert_not_awaited()
        service.resolve_devices_by_ids.assert_not_awaited()
        self.assertEqual(sorted(context.devices), ["live-1", "live-2"])
        self.assertEqual(context.metadata["n1.total"], 2)

    async def test_the_saved_inventory_wins_over_a_stale_static_device_list(self) -> None:
        service = _source_service()
        config = _config(inventory_id=42, inventory_type="static", device_ids=["old-a", "old-b"])

        context = await _run(config, service)

        service.resolve_saved_inventory_devices_by_id.assert_awaited_once()
        service.resolve_devices_by_ids.assert_not_awaited()
        self.assertEqual(sorted(context.devices), ["live-1", "live-2"])

    async def test_two_runs_see_an_edited_inventory(self) -> None:
        service = _source_service()
        config = _config(inventory_id=42, device_filter=_TREE)

        first = await _run(config, service)
        service.resolve_saved_inventory_devices_by_id.return_value = [_dev("edited")]
        second = await _run(config, service)

        self.assertEqual(sorted(first.devices), ["live-1", "live-2"])
        self.assertEqual(sorted(second.devices), ["edited"])

    async def test_run_parameter_and_fixed_id_use_the_same_call(self) -> None:
        fixed_service, param_service = _source_service(), _source_service()

        await _run(_config(inventory_id=42), fixed_service)
        await _run(
            _config(inventory_source="run_param", inventory_param="target"),
            param_service,
            run_inputs={"target": "42"},
        )

        for service in (fixed_service, param_service):
            service.resolve_saved_inventory_devices_by_id.assert_awaited_once_with(42, "alice")

    async def test_a_run_parameter_takes_precedence_over_the_fixed_id(self) -> None:
        service = _source_service()
        config = _config(inventory_id=1, inventory_source="run_param", inventory_param="target")

        await _run(config, service, run_inputs={"target": "9"})

        service.resolve_saved_inventory_devices_by_id.assert_awaited_once_with(9, "alice")

    async def test_the_acting_user_scopes_access_and_system_runs_have_none(self) -> None:
        service = _source_service()

        await _run(_config(inventory_id=42), service, username=None)

        service.resolve_saved_inventory_devices_by_id.assert_awaited_once_with(42, None)


class AdHocSnapshotStillWorksTests(unittest.IsolatedAsyncioTestCase):
    async def test_filter_without_an_inventory_id_uses_its_own_filter(self) -> None:
        service = _source_service()

        context = await _run(_config(device_filter=_TREE), service)

        service.resolve_saved_inventory_devices_by_id.assert_not_awaited()
        service.preview_inventory.assert_awaited_once()
        operations = service.preview_inventory.await_args.args[0]
        self.assertEqual(operations[0].conditions[0].value, "OLD-SNAPSHOT")
        self.assertEqual(list(context.devices), ["snap"])

    async def test_the_own_filter_is_evaluated_strictly(self) -> None:
        # A failed condition must fail the step, not select another device set.
        service = _source_service()

        await _run(_config(device_filter=_TREE), service)

        self.assertIs(service.preview_inventory.await_args.kwargs.get("strict"), True)

    async def test_a_failed_condition_fails_the_step(self) -> None:
        service = _source_service()
        service.preview_inventory.side_effect = InventoryEvaluationError("a condition failed")

        with self.assertRaises(InventoryEvaluationError):
            await _run(_config(device_filter=_TREE), service)

    async def test_static_list_without_an_inventory_id_uses_its_own_ids(self) -> None:
        service = _source_service()

        context = await _run(_config(inventory_type="static", device_ids=["st"]), service)

        service.resolve_devices_by_ids.assert_awaited_once_with(["st"])
        service.resolve_saved_inventory_devices_by_id.assert_not_awaited()
        self.assertEqual(list(context.devices), ["st"])

    async def test_empty_or_zero_inventory_id_counts_as_no_inventory(self) -> None:
        for empty in (None, 0, ""):
            with self.subTest(inventory_id=empty):
                service = _source_service()
                await _run(_config(inventory_id=empty, device_filter=_TREE), service)
                service.resolve_saved_inventory_devices_by_id.assert_not_awaited()
                service.preview_inventory.assert_awaited_once()


_EMPTY_GROUP = {"id": "root", "logic": "AND", "negate": False, "items": []}


class EmptySelectionIsRefusedTests(unittest.IsolatedAsyncioTestCase):
    """No inventory and no condition must fail, never expand to every device in Nautobot."""

    async def test_no_inventory_and_an_empty_filter_fails_before_nautobot_is_queried(self) -> None:
        for name, filter_config in (
            ("empty group", {"device_filter": _EMPTY_GROUP}),
            ("empty dict", {"device_filter": {}}),
            ("missing", {}),
            ("none", {"device_filter": None}),
        ):
            with self.subTest(device_filter=name):
                service = _source_service()
                with self.assertRaisesRegex(ValueError, "no inventory"):
                    await _run(_config(**filter_config), service)
                service.preview_inventory.assert_not_awaited()

    async def test_an_empty_or_zero_inventory_id_does_not_reopen_the_all_devices_path(self) -> None:
        for empty in (None, 0, ""):
            with self.subTest(inventory_id=empty):
                service = _source_service()
                with self.assertRaisesRegex(ValueError, "no inventory"):
                    await _run(_config(inventory_id=empty, device_filter=_EMPTY_GROUP), service)
                service.preview_inventory.assert_not_awaited()

    async def test_a_group_holding_only_empty_groups_is_refused_too(self) -> None:
        nested = {"id": "root", "logic": "AND", "negate": False, "items": [dict(_EMPTY_GROUP)]}
        service = _source_service()
        with self.assertRaisesRegex(ValueError, "no inventory"):
            await _run(_config(device_filter=nested), service)
        service.preview_inventory.assert_not_awaited()

    async def test_a_saved_inventory_with_an_empty_copy_is_not_affected(self) -> None:
        service = _source_service()
        context = await _run(_config(inventory_id=42, device_filter=_EMPTY_GROUP), service)
        self.assertEqual(list(context.devices), ["live-1", "live-2"])

    async def test_a_filter_with_a_condition_is_not_affected(self) -> None:
        service = _source_service()
        context = await _run(_config(device_filter=_TREE), service)
        self.assertEqual(list(context.devices), ["snap"])

    async def test_an_empty_static_list_still_selects_nothing(self) -> None:
        service = _source_service(static=[])
        context = await _run(_config(inventory_type="static", device_ids=[]), service)
        self.assertEqual(context.devices, {})


class ErrorTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_deleted_inventory_fails_the_step_and_names_it(self) -> None:
        service = _source_service()
        service.resolve_saved_inventory_devices_by_id.side_effect = ValueError(
            "Inventory with ID 2 not found"
        )
        config = _config(inventory_id=2, inventory_name="Full lab env", device_filter=_TREE)

        with self.assertRaises(ValueError) as ctx:
            await _run(config, service)

        message = str(ctx.exception)
        self.assertIn("get-nautobot-devices", message)
        self.assertIn("2", message)
        self.assertIn("Full lab env", message)
        self.assertIn("not found", message)
        service.preview_inventory.assert_not_awaited()  # never silently falls back to the copy

    async def test_a_private_inventory_of_someone_else_is_reported_as_inaccessible(self) -> None:
        service = _source_service()
        service.resolve_saved_inventory_devices_by_id.side_effect = PermissionError("private")

        with self.assertRaises(ValueError) as ctx:
            await _run(_config(inventory_id=3), service)

        self.assertIn("not accessible", str(ctx.exception))

    async def test_a_non_numeric_inventory_reference_is_a_configuration_error(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            await _run(_config(inventory_id="abc"), _source_service())

        self.assertIn("inventory id", str(ctx.exception))

    async def test_run_parameter_missing_from_the_run_inputs_still_fails(self) -> None:
        config = _config(inventory_source="run_param", inventory_param="target")

        with self.assertRaises(ValueError):
            await _run(config, _source_service(), run_inputs={})

    async def test_source_id_is_still_required(self) -> None:
        with self.assertRaises(ValueError):
            await _run({"inventory_id": 1}, _source_service())


_UNSORTED = [_dev(name) for name in ("d", "a", "e", "c", "b")]


class LimitOffsetTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_window_keeps_the_list_and_its_order(self) -> None:
        service = _source_service(filter=list(_UNSORTED))

        for blank in ({}, {"limit": None, "offset": None}, {"limit": "", "offset": " "}):
            with self.subTest(config=blank):
                outcome = await _run_outcome(_config(device_filter=_TREE, **blank), service)
                self.assertEqual(list(outcome.context.devices), ["d", "a", "e", "c", "b"])
                self.assertEqual(outcome.summary, "found 5 device(s)")

    async def test_limit_takes_the_first_devices_by_name(self) -> None:
        service = _source_service(filter=list(_UNSORTED))

        outcome = await _run_outcome(_config(device_filter=_TREE, limit=2), service)

        self.assertEqual(list(outcome.context.devices), ["a", "b"])
        self.assertEqual(outcome.context.metadata["n1.total"], 2)
        self.assertEqual(outcome.summary, "found 2 of 5 device(s) (offset 0, limit 2)")

    async def test_offset_alone_skips_the_first_devices(self) -> None:
        service = _source_service(filter=list(_UNSORTED))

        context = await _run(_config(device_filter=_TREE, offset=3), service)

        self.assertEqual(list(context.devices), ["d", "e"])

    async def test_limit_and_offset_take_a_window(self) -> None:
        service = _source_service(filter=list(_UNSORTED))

        outcome = await _run_outcome(_config(device_filter=_TREE, limit="2", offset="1"), service)

        self.assertEqual(list(outcome.context.devices), ["b", "c"])
        self.assertEqual(outcome.summary, "found 2 of 5 device(s) (offset 1, limit 2)")

    async def test_window_past_the_end_selects_nothing_but_succeeds(self) -> None:
        service = _source_service(filter=list(_UNSORTED))

        outcome = await _run_outcome(_config(device_filter=_TREE, offset=10, limit=5), service)

        self.assertEqual(outcome.name, "success")
        self.assertEqual(outcome.context.devices, {})

    async def test_ties_on_name_are_ordered_by_id(self) -> None:
        devices = [
            DeviceInfo(id="z", name="same"),
            DeviceInfo(id="y", name=None),
            DeviceInfo(id="x", name="same"),
        ]
        service = _source_service(filter=devices)

        context = await _run(_config(device_filter=_TREE, limit=3), service)

        self.assertEqual(list(context.devices), ["y", "x", "z"])

    async def test_window_applies_to_every_resolution_path(self) -> None:
        configs = {
            "saved": _config(inventory_id=42, limit=1, offset=1),
            "static": _config(inventory_type="static", device_ids=["x"], limit=1, offset=1),
            "filter": _config(device_filter=_TREE, limit=1, offset=1),
        }
        for path, config in configs.items():
            with self.subTest(path=path):
                service = _source_service(**{path: list(_UNSORTED)})
                context = await _run(config, service)
                self.assertEqual(list(context.devices), ["b"])

    async def test_parsing_matches_the_preview_rules(self) -> None:
        # Pinned against frontend utils/device-window.test.ts (REVIEW R-03).
        service = _source_service(filter=list(_UNSORTED))
        context = await _run(_config(device_filter=_TREE, limit="1_000", offset=" +03 "), service)
        self.assertEqual(list(context.devices), ["d", "e"])

        for text in ("2.0", "2e1", "1__0", "_1", "0x10"):
            with self.subTest(limit=text), self.assertRaises(ValueError):
                await _run(_config(device_filter=_TREE, limit=text), _source_service())

    async def test_names_outside_the_bmp_sort_by_code_point(self) -> None:
        # Same order as compareCodePoints in the preview (REVIEW R-03).
        devices = [DeviceInfo(id="emoji", name="\U0001f600"), DeviceInfo(id="pua", name="\ue000")]
        service = _source_service(filter=devices)

        context = await _run(_config(device_filter=_TREE, limit=2), service)

        self.assertEqual(list(context.devices), ["pua", "emoji"])

    async def test_invalid_values_fail_before_nautobot_is_called(self) -> None:
        bad = [
            {"limit": 0},
            {"limit": -1},
            {"offset": -1},
            {"limit": "abc"},
            {"limit": True},
            {"offset": 1.5},
        ]
        for values in bad:
            with self.subTest(values=values):
                service = _source_service()
                with self.assertRaises(ValueError) as ctx:
                    await _run(_config(device_filter=_TREE, **values), service)
                self.assertIn("get-nautobot-devices", str(ctx.exception))
                service.preview_inventory.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()

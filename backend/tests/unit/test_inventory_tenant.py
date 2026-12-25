"""The ``tenant`` inventory field: a tenant name, equals only."""

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, MagicMock

from pydantic import ValidationError

from models.sources_nautobot import DeviceInfo, LogicalCondition, LogicalOperation
from routers.sources.nautobot.ops import get_field_options
from services.ai_assistant.data_sharing import DataClass
from services.ai_assistant.inventory_filter import (
    VALUE_LIST_FIELDS,
    allowed_operators,
    field_data_class,
)
from services.nautobot.credentials import NautobotCredentials
from services.sources.nautobot.evaluator import NautobotSourceEvaluator
from services.sources.nautobot.metadata_service import NautobotSourceMetadataService
from services.sources.nautobot.query_service import NautobotSourceQueryService

_CREDS = NautobotCredentials(url="http://nb.test", token="tok")


def _condition(value: str, operator: str = "equals") -> LogicalCondition:
    return LogicalCondition(field="tenant", operator=operator, value=value)


def _query_service(devices: list[dict]) -> NautobotSourceQueryService:
    nautobot = MagicMock()
    nautobot.graphql_query = AsyncMock(return_value={"data": {"devices": devices}})
    return NautobotSourceQueryService(nautobot, _CREDS)


class ConditionValidationTests(unittest.TestCase):
    def test_only_equals_is_accepted(self) -> None:
        self.assertEqual(_condition("Tenant-1").value, "Tenant-1")
        for operator in ("not_equals", "contains", "not_contains"):
            with self.subTest(operator=operator), self.assertRaises(ValidationError):
                _condition("Tenant-1", operator)


class EvaluationTests(unittest.IsolatedAsyncioTestCase):
    async def test_matches_the_tenant_name_and_skips_devices_without_one(self) -> None:
        service = _query_service(
            [
                {"id": "d1", "tenant": {"name": "Tenant-1"}},
                {"id": "d2", "tenant": {"name": "Tenant-2"}},
                {"id": "d3", "tenant": None},
            ]
        )
        evaluator = NautobotSourceEvaluator(service)
        operation = LogicalOperation(operation_type="AND", conditions=[_condition("Tenant-1")])

        ids, _, devices = await evaluator._execute_operation(operation)

        self.assertEqual(ids, {"d1"})
        self.assertEqual(devices["d1"].tenant, "Tenant-1")
        query = service._nautobot.graphql_query.await_args.args[0]
        self.assertIn("tenant {", query)

    async def test_tenant_survives_the_cache_round_trip(self) -> None:
        service = _query_service([])
        device = DeviceInfo(id="d1", tenant="Tenant-1")

        parsed = service._parse_device_from_cache(device.model_dump())

        self.assertEqual(parsed.tenant, "Tenant-1")


class LiveQueryFieldTests(unittest.IsolatedAsyncioTestCase):
    async def test_every_live_device_query_asks_for_the_tenant(self) -> None:
        calls = (
            ("_query_devices_by_location", ("City A",)),
            ("_query_devices_by_contact_team", ("team:noc",)),
            ("_query_devices_by_ip_prefix", ("10.0.0.0/8",)),
            ("_query_devices_by_primary_prefix", ("10.0.0.0/8",)),
        )
        for method, args in calls:
            with self.subTest(method=method):
                service = _query_service([])
                await getattr(service, method)(*args)
                query = service._nautobot.graphql_query.await_args.args[0]
                self.assertIn("tenant {", query)


class FieldValueTests(unittest.IsolatedAsyncioTestCase):
    async def test_lists_tenant_names_sorted(self) -> None:
        nautobot = MagicMock()
        nautobot.graphql_query = AsyncMock(
            return_value={"data": {"tenants": [{"name": "beta"}, {"name": "Alpha"}]}}
        )
        service = NautobotSourceMetadataService(nautobot, _CREDS)

        values = await service.get_field_values("tenant")

        self.assertEqual(
            values,
            [{"value": "Alpha", "label": "Alpha"}, {"value": "beta", "label": "beta"}],
        )

    async def test_a_failed_read_is_an_error_not_an_empty_list(self) -> None:
        nautobot = MagicMock()
        nautobot.graphql_query = AsyncMock(side_effect=RuntimeError("down"))
        service = NautobotSourceMetadataService(nautobot, _CREDS)

        with self.assertRaises(RuntimeError):
            await service.get_field_values("tenant")


class OfferedFieldTests(unittest.IsolatedAsyncioTestCase):
    async def test_field_options_and_assistant_rules_know_tenant(self) -> None:
        options = await get_field_options(MagicMock())

        self.assertIn({"value": "tenant", "label": "Tenant"}, options["fields"])
        self.assertIn("tenant", VALUE_LIST_FIELDS)
        self.assertEqual(allowed_operators("tenant"), ("equals",))
        self.assertEqual(field_data_class("tenant"), DataClass.INVENTORY)

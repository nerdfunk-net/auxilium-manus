"""The ``contact_team`` inventory field: ``contact:<name>`` / ``team:<name>``, equals only."""

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, MagicMock

from pydantic import ValidationError

from core.domain_exceptions import InvalidFilterInputError
from models.sources_nautobot import (
    DeviceInfo,
    LogicalCondition,
    LogicalOperation,
    split_contact_team_value,
)
from services.nautobot.credentials import NautobotCredentials
from services.sources.nautobot.evaluator import NautobotSourceEvaluator
from services.sources.nautobot.live_query_mixin import NautobotLiveQueryMixin
from services.sources.nautobot.metadata_service import NautobotSourceMetadataService
from utils.inventory_converter import validate_conditions_for_save

_CREDS = NautobotCredentials(url="http://nb.test", token="tok")


def _condition(value: str, operator: str = "equals") -> LogicalCondition:
    return LogicalCondition(field="contact_team", operator=operator, value=value)


class ConditionValidationTests(unittest.TestCase):
    def test_contact_and_team_values_pass(self) -> None:
        for value in ("contact:contact-1", "team:noc", "team:a: b"):
            with self.subTest(value=value):
                self.assertEqual(_condition(value).value, value)

    def test_value_without_kind_or_name_is_rejected(self) -> None:
        for value in ("", "noc", "contact:", "team:  ", "role:noc"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                _condition(value)

    def test_only_equals_is_accepted(self) -> None:
        for operator in ("not_equals", "contains", "not_contains"):
            with self.subTest(operator=operator), self.assertRaises(ValidationError):
                _condition("team:noc", operator)


class QueryTests(unittest.IsolatedAsyncioTestCase):
    def _service(self) -> NautobotLiveQueryMixin:
        service = NautobotLiveQueryMixin.__new__(NautobotLiveQueryMixin)
        service._nautobot = MagicMock()
        service._nautobot.graphql_query = AsyncMock(return_value={"data": {"devices": []}})
        service._credentials = _CREDS
        service._parse_device_data = MagicMock(return_value=[])
        return service

    async def test_kind_selects_the_argument_and_name_is_a_variable(self) -> None:
        for value, argument, name in (
            ("contact:contact-1", "contacts", "contact-1"),
            ('team:no"c) { id }', "teams", 'no"c) { id }'),
        ):
            with self.subTest(value=value):
                service = self._service()
                await service._query_devices_by_contact_team(value)
                call = service._nautobot.graphql_query.await_args
                query, variables = call.args[0], call.args[1]
                self.assertIn(f"devices ({argument}: $name_filter)", query)
                self.assertNotIn(name, query)
                self.assertEqual(variables, {"name_filter": [name]})
                self.assertTrue(call.kwargs["strict"])


class EvaluatorTests(unittest.IsolatedAsyncioTestCase):
    def _evaluator(self, **mock_kwargs) -> tuple[NautobotSourceEvaluator, MagicMock]:
        query_service = MagicMock()
        query_service._query_devices_by_contact_team = AsyncMock(**mock_kwargs)
        return NautobotSourceEvaluator(query_service), query_service

    async def test_condition_uses_the_contact_team_query(self) -> None:
        evaluator, query_service = self._evaluator(return_value=[DeviceInfo(id="d1", name="d1")])
        operation = LogicalOperation(operation_type="AND", conditions=[_condition("team:noc")])

        ids, _, _ = await evaluator._execute_operation(operation)

        self.assertEqual(ids, {"d1"})
        query_service._query_devices_by_contact_team.assert_awaited_once_with("team:noc")

    async def test_failed_query_is_recorded(self) -> None:
        evaluator, _ = self._evaluator(side_effect=RuntimeError("unknown choice"))

        ids, _, _ = await evaluator._execute_condition(_condition("team:gone"))

        self.assertEqual(ids, set())
        self.assertEqual(evaluator.failures, ["contact_team equals"])


class FieldValueTests(unittest.IsolatedAsyncioTestCase):
    async def test_lists_contacts_and_teams_once_each(self) -> None:
        async def rest_request(endpoint: str, *args: object, **kwargs: object) -> dict:
            if endpoint.startswith("extras/contacts/"):
                return {"results": [{"name": "zoe"}, {"name": "amy"}, {"name": "amy"}]}
            return {"results": [{"name": "noc"}, {"name": ""}]}

        nautobot = MagicMock()
        nautobot.rest_request = AsyncMock(side_effect=rest_request)
        service = NautobotSourceMetadataService(nautobot, _CREDS)

        values = await service.get_field_values("contact_team")

        self.assertEqual(
            values,
            [
                {"value": "contact:amy", "label": "amy (Contact)"},
                {"value": "team:noc", "label": "noc (Team)"},
                {"value": "contact:zoe", "label": "zoe (Contact)"},
            ],
        )


class PrefixCaseTests(unittest.TestCase):
    def test_the_kind_may_be_written_in_any_case(self) -> None:
        self.assertEqual(split_contact_team_value("Team:NOC"), ("team", "NOC"))
        self.assertEqual(_condition("Contact:Jane").value, "Contact:Jane")


class FailedListTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_failed_contact_list_is_an_error_not_an_empty_list(self) -> None:
        nautobot = MagicMock()
        nautobot.rest_request = AsyncMock(side_effect=RuntimeError("down"))
        service = NautobotSourceMetadataService(nautobot, _CREDS)

        with self.assertRaises(RuntimeError):
            await service.get_field_values("contact_team")


class SaveValidationTests(unittest.TestCase):
    def _conditions(self, operator: str, value: str) -> list[dict]:
        item = {"id": "1", "field": "contact_team", "operator": operator, "value": value}
        group = {"type": "group", "logic": "NOT", "internalLogic": "AND", "items": [item]}
        return [{"version": 2, "tree": {"type": "root", "internalLogic": "AND", "items": [group]}}]

    def test_bad_contact_team_condition_is_not_saved(self) -> None:
        for operator, value in (("equals", "noc"), ("not_equals", "team:noc")):
            with self.subTest(value=value), self.assertRaises(InvalidFilterInputError):
                validate_conditions_for_save(self._conditions(operator, value))

    def test_good_contact_team_condition_is_saved(self) -> None:
        validate_conditions_for_save(self._conditions("equals", "team:noc"))

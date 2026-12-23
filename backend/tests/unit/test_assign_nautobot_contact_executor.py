"""Tests for workflow_steps/assign_nautobot_contact/executor.py."""

from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from models.workflow_context import DeviceContext, DeviceStatus, WorkflowContext
from services.nautobot.common.exceptions import NautobotAPIError
from tests.unit._step_helpers import make_pool, make_run
from workflow_steps.assign_nautobot_contact import executor as mod

DEVICE_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
ANN = "11111111-1111-1111-1111-111111111111"
OPS = "22222222-2222-2222-2222-222222222222"
BILLING = "33333333-3333-3333-3333-333333333333"
ADMIN = "44444444-4444-4444-4444-444444444444"
ACTIVE = "55555555-5555-5555-5555-555555555555"
PLANNED = "66666666-6666-6666-6666-666666666666"


def _row(kind: str, target: str, role: str, status: str, assoc: str) -> dict[str, Any]:
    return {
        "association_id": assoc, "kind": kind, "id": target, "name": assoc,
        "role": {"id": role, "name": "role"}, "status": {"id": status, "name": "status"},
    }


def _config(mode: str = "add", **extra: Any) -> dict[str, Any]:
    return {
        "nautobot_source_id": "src",
        "mode": mode,
        "assignments": [
            {"kind": "contact", "id": ANN, "name": "Ann", "role_id": BILLING,
             "role_name": "Billing", "status_id": ACTIVE},
            {"kind": "team", "id": OPS, "name": "Ops", "role_id": ADMIN, "status_id": ACTIVE},
        ],
        **extra,
    }


class ParseConfigTests(unittest.TestCase):
    def test_rejects_bad_configs(self) -> None:
        good = _config()["assignments"][0]
        bad = [
            {},
            _config(mode="merge"),
            _config(assignments=[]),
            _config(assignments=["x"]),
            _config(assignments=[{**good, "kind": "group"}]),
            _config(assignments=[{**good, "id": ""}]),
            _config(assignments=[{**good, "role_id": "Billing"}]),
            _config(assignments=[{**good, "status_id": None}]),
            _config(assignments=[good, good]),
        ]
        for config in bad:
            with self.assertRaises(ValueError, msg=repr(config)):
                mod._parse_config(config)


class ExecuteTests(unittest.IsolatedAsyncioTestCase):
    async def _run(
        self,
        config: dict[str, Any],
        existing: list[dict[str, Any]],
        *,
        found: str | None = DEVICE_ID,
        create_error: Exception | None = None,
    ):
        calls: list[tuple[str, str]] = []

        async def rest_request(endpoint: str, method: str = "GET", data: Any = None) -> dict:
            if method == "POST" and create_error is not None:
                raise create_error
            calls.append((method, data.get("contact") or data.get("team") or data["status"])
                         if data else (method, endpoint))
            return {}

        client = MagicMock()
        client.rest_request = rest_request
        device = DeviceContext(id="d1", name="r1", hostname="r1", status=DeviceStatus.OK)
        context = WorkflowContext(run_id="r", workflow_id="1", devices={"d1": device})
        with (
            patch.object(mod, "bind_nautobot", return_value=MagicMock(client=client)),
            patch.object(mod, "resolve_nautobot_device_id", AsyncMock(return_value=found)),
            patch.object(mod, "fetch_contact_associations", AsyncMock(return_value=existing)),
        ):
            outcomes = await mod.execute(
                config=config, context=context, run=make_run(), artifact_service=MagicMock(),
                node_id="n1", device_sessions=make_pool(),
            )
        return {o.name: o.context.devices for o in outcomes}, calls

    async def test_add_creates_only_the_missing_and_removes_nothing(self) -> None:
        existing = [
            _row("contact", ANN, BILLING, PLANNED, "a1"),
            _row("contact", ANN, ADMIN, ACTIVE, "a2"),
        ]
        outcomes, calls = await self._run(_config(), existing)
        self.assertIn("d1", outcomes["success"])
        self.assertEqual(calls, [("POST", OPS)])

    async def test_replace_adds_first_then_updates_then_removes_the_rest(self) -> None:
        existing = [
            _row("contact", ANN, BILLING, PLANNED, "a1"),
            _row("contact", ANN, ADMIN, ACTIVE, "a2"),
        ]
        _outcomes, calls = await self._run(_config("replace"), existing)
        self.assertEqual(
            calls,
            [
                ("POST", OPS),
                ("PATCH", ACTIVE),
                ("DELETE", "extras/contact-associations/a2/"),
            ],
        )

    async def test_failed_create_in_replace_removes_nothing(self) -> None:
        outcomes, calls = await self._run(
            _config("replace"),
            [_row("contact", ANN, ADMIN, ACTIVE, "a2")],
            create_error=NautobotAPIError("REST request failed with status 400", http_status=400),
        )
        self.assertIn("d1", outcomes["failure"])
        self.assertEqual(calls, [])

    async def test_dry_run_writes_nothing_and_lists_the_changes(self) -> None:
        outcomes, calls = await self._run(
            _config("replace", dry_run=True), [_row("contact", ANN, ADMIN, ACTIVE, "a2")]
        )
        self.assertEqual(calls, [])
        self.assertEqual(
            outcomes["success"]["d1"].dry_run_results["n1"],
            {
                "would_add": ["contact Ann (Billing)", "team Ops"],
                "would_update_status": [],
                "would_remove": ["contact a2 (role)"],
            },
        )

    async def test_unknown_device_fails(self) -> None:
        outcomes, calls = await self._run(_config(), [], found=None)
        self.assertEqual(outcomes["failure"]["d1"].errors[0].code, "not_found")
        self.assertEqual(calls, [])

    async def test_empty_branch_is_a_no_op(self) -> None:
        context = WorkflowContext(run_id="r", workflow_id="1", devices={})
        outcomes = await mod.execute(
            config=_config(), context=context, run=make_run(), artifact_service=MagicMock(),
            node_id="n1", device_sessions=make_pool(),
        )
        self.assertEqual([o.name for o in outcomes], ["success"])


if __name__ == "__main__":
    unittest.main()

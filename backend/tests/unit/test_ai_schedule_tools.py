"""Ask the Net: ``list_workflow_schedules`` and ``list_report_schedules``."""

from __future__ import annotations

import asyncio
import json
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from services.ai_assistant import schedule_reader
from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.providers.base import ToolCall
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.schedule_reader import (
    DbReportScheduleReader,
    DbWorkflowScheduleReader,
    ScheduleAccessError,
)
from services.ai_assistant.tools.base import Toolbox, ToolContext
from services.ai_assistant.tools.schedule_tools import (
    MAX_LISTED,
    REPORT_SCHEDULES_KEY,
    WORKFLOW_SCHEDULES_KEY,
    build_report_schedule_tools,
    build_workflow_schedule_tools,
)

LATER = datetime.now(UTC) + timedelta(days=3)


def _schedule(**over: Any) -> SimpleNamespace:
    fields: dict[str, Any] = {
        "id": 1,
        "workflow_id": 11,
        "name": "nightly",
        "schedule_type": "cron",
        "cron_expression": "0 2 * * *",
        "run_at": None,
        "enabled": True,
        "last_triggered_at": None,
        "run_inputs": {"password": "do-not-show"},
        "email": None,
        "mattermost": None,
    }
    return SimpleNamespace(**{**fields, **over})


class _Rbac:
    granted: set[tuple[str, str]] = set()

    def __init__(self, _db: object) -> None:
        pass

    def has_permission(self, _user_id: int, resource: str, action: str) -> bool:
        return (resource, action) in self.granted


class _Session:
    def __enter__(self) -> object:
        return object()

    def __exit__(self, *_: object) -> None:
        pass


class ReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        _Rbac.granted = {("workflows", "execute"), ("reports", "read")}
        for name, value in (("RBACService", _Rbac), ("SessionLocal", _Session)):
            patcher = patch.object(schedule_reader, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_workflow_schedules_are_the_visible_ones_without_run_inputs(self) -> None:
        with patch.object(schedule_reader, "ScheduleRepository") as repo:
            repo.return_value.list_visible.return_value = [(_schedule(), "Backup")]
            rows = asyncio.run(DbWorkflowScheduleReader(7).list_schedules())

        repo.return_value.list_visible.assert_called_once_with(7)
        self.assertEqual(rows[0]["workflow"], "Backup")
        self.assertEqual(rows[0]["workflow_id"], 11)
        self.assertEqual(rows[0]["cron_expression"], "0 2 * * *")
        self.assertIsNotNone(rows[0]["next_run_at"])
        self.assertNotIn("do-not-show", json.dumps(rows, default=str))

    def test_a_one_time_schedule_in_the_past_has_no_next_run(self) -> None:
        past = datetime.now(UTC) - timedelta(hours=1)
        for run_at in (past, past.replace(tzinfo=None), LATER):
            schedule = _schedule(schedule_type="once", cron_expression=None, run_at=run_at)
            with (
                self.subTest(run_at=run_at),
                patch.object(schedule_reader, "ScheduleRepository") as repo,
            ):
                repo.return_value.list_visible.return_value = [(schedule, "Backup")]
                row = asyncio.run(DbWorkflowScheduleReader(7).list_schedules())[0]
                self.assertEqual(row["next_run_at"], LATER if run_at == LATER else None)
                self.assertEqual(row["run_at"], run_at)

    def test_report_schedules_name_the_channels_but_no_recipient(self) -> None:
        schedule = _schedule(email={"to": ["boss@example.org"]}, enabled=False)
        with patch.object(schedule_reader, "ReportSchedulesRepository") as repo:
            repo.return_value.list_with_report_name.return_value = [(schedule, "Serials")]
            repo.return_value.last_status_by_schedule.return_value = {1: "failed"}
            rows = asyncio.run(DbReportScheduleReader(7).list_schedules())

        self.assertEqual(rows[0]["report"], "Serials")
        self.assertEqual(rows[0]["delivery"], ["email"])
        self.assertEqual(rows[0]["last_status"], "failed")
        self.assertIsNone(rows[0]["next_run_at"])  # disabled
        self.assertNotIn("boss@example.org", json.dumps(rows, default=str))

    def test_each_reader_checks_its_permission(self) -> None:
        _Rbac.granted = set()
        for reader in (DbWorkflowScheduleReader(7), DbReportScheduleReader(7)):
            with self.subTest(reader=type(reader).__name__), self.assertRaises(ScheduleAccessError):
                asyncio.run(reader.list_schedules())


def _row(number: int, *, enabled: bool = True, next_run: datetime | None = None) -> dict:
    return {"id": number, "name": f"s{number}", "enabled": enabled, "next_run_at": next_run}


class _Reader:
    def __init__(self, rows: list[dict] | None = None) -> None:
        self.rows = rows

    async def list_schedules(self) -> list[dict]:
        if self.rows is None:
            raise ScheduleAccessError
        return self.rows


def _call(name: str, reader: _Reader, **args: Any):
    tools = (*build_workflow_schedule_tools(), *build_report_schedule_tools())
    context = ToolContext(
        user_id=1,
        redactor=Redactor(),
        sharing=SharingPolicy(),
        extras={WORKFLOW_SCHEDULES_KEY: reader, REPORT_SCHEDULES_KEY: reader},
    )
    return asyncio.run(Toolbox(tools, context).execute(ToolCall("1", name, args)))


class ToolTests(unittest.TestCase):
    def test_enabled_schedules_come_first_soonest_first(self) -> None:
        reader = _Reader(
            [
                _row(1, enabled=False),
                _row(2, next_run=LATER + timedelta(days=1)),
                _row(3, next_run=LATER),
            ]
        )
        for tool in ("list_workflow_schedules", "list_report_schedules"):
            with self.subTest(tool=tool):
                data = json.loads(_call(tool, reader).content)
                self.assertEqual([s["id"] for s in data["schedules"]], [3, 2, 1])
                self.assertEqual((data["total"], data["enabled"]), (3, 2))

    def test_enabled_only_and_the_cap(self) -> None:
        rows = [_row(n) for n in range(MAX_LISTED + 5)] + [_row(999, enabled=False)]

        out = _call("list_workflow_schedules", _Reader(rows), enabled_only=True)

        data = json.loads(out.content)
        self.assertEqual(data["total"], MAX_LISTED + 5)
        self.assertEqual(len(data["schedules"]), MAX_LISTED)
        self.assertTrue(out.truncated)

    def test_a_name_finds_a_schedule_beyond_the_cap(self) -> None:
        rows = [
            {**_row(n, next_run=LATER), "workflow": "Other", "workflow_id": 1}
            for n in range(MAX_LISTED)
        ]
        wanted = {**_row(900), "workflow": "Config Backup", "workflow_id": 2}
        by_label = {**_row(901), "name": "Backup site B", "report": "Serials"}

        for tool, args, rows_in, expected in (
            ("list_workflow_schedules", {"name_contains": "config BACKUP"}, [wanted], [900]),
            ("list_workflow_schedules", {"workflow_id": 2}, [wanted], [900]),
            ("list_report_schedules", {"name_contains": "site b"}, [by_label], [901]),
            ("list_report_schedules", {"name_contains": "serial"}, [by_label], [901]),
        ):
            with self.subTest(args=args):
                data = json.loads(_call(tool, _Reader([*rows, *rows_in]), **args).content)
                self.assertEqual([s["id"] for s in data["schedules"]], expected)
                self.assertEqual(data["total"], 1)

    def test_a_cut_list_says_that_a_missing_name_may_exist(self) -> None:
        rows = [_row(n) for n in range(MAX_LISTED + 1)]

        data = json.loads(_call("list_workflow_schedules", _Reader(rows)).content)

        self.assertIn("name_contains", data["note"])

    def test_workflows_sharing_a_name_stay_apart(self) -> None:
        rows = [{**_row(n), "workflow": "Backup", "workflow_id": n + 10} for n in (1, 2)]

        data = json.loads(_call("list_workflow_schedules", _Reader(rows)).content)

        self.assertEqual({s["workflow_id"] for s in data["schedules"]}, {11, 12})

    def test_no_permission_is_an_error_answer(self) -> None:
        for tool in ("list_workflow_schedules", "list_report_schedules"):
            with self.subTest(tool=tool):
                out = _call(tool, _Reader(None))
                self.assertTrue(out.is_error)

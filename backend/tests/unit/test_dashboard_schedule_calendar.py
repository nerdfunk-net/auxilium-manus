"""DashboardService.schedule_calendar: past runs (start/stop) and planned fires (start only)."""

from __future__ import annotations

import unittest
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from core.models.runs import WorkflowRun
from core.models.schedules import WorkflowSchedule
from core.models.users import User
from core.models.workflows import Workflow
from services.dashboard.dashboard_service import DashboardService
from services.dashboard.schedule_calendar import (
    MAX_EVENTS_TOTAL,
    MAX_RANGE,
    CalendarRangeError,
)

NOW = datetime(2030, 3, 15, 10, 30, tzinfo=UTC)
START = NOW - timedelta(days=7)
END = NOW + timedelta(days=7)


def _session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    User.metadata.create_all(
        engine,
        tables=[
            User.__table__,
            Workflow.__table__,
            WorkflowSchedule.__table__,
            WorkflowRun.__table__,
        ],
    )
    return sessionmaker(bind=engine)()


class ScheduleCalendarTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = _session()
        self.user = User(username="alice", password_hash="h", is_active=True)
        self.db.add(self.user)
        self.db.commit()
        self.service = DashboardService(self.db)

    def _workflow(
        self, name: str = "backup", visibility: str = "public", creator: int | None = None
    ):
        wf = Workflow(name=name, creator_id=creator or self.user.id, visibility=visibility)
        self.db.add(wf)
        self.db.commit()
        return wf

    def _schedule(self, wf: Workflow, **kwargs) -> WorkflowSchedule:
        values = {"schedule_type": "once", "enabled": True, "name": "nightly"}
        values.update(kwargs)
        schedule = WorkflowSchedule(workflow_id=wf.id, uuid=str(uuid.uuid4()), **values)
        self.db.add(schedule)
        self.db.commit()
        return schedule

    def _run(
        self, wf: Workflow, *, schedule: WorkflowSchedule | None = None, **kwargs
    ) -> WorkflowRun:
        values = {
            "trigger_type": "scheduled",
            "status": "success",
            "created_at": NOW - timedelta(days=1),
        }
        values.update(kwargs)
        run = WorkflowRun(
            uuid=str(uuid.uuid4()),
            workflow_id=wf.id,
            schedule_id=schedule.id if schedule else None,
            **values,
        )
        self.db.add(run)
        self.db.commit()
        return run

    def _events(self, **kwargs):
        return self.service.schedule_calendar(self.user.id, START, END, now=NOW, **kwargs)

    def test_past_run_uses_real_start_and_stop(self) -> None:
        wf = self._workflow()
        schedule = self._schedule(wf, schedule_type="cron", cron_expression="0 2 * * *")
        started = NOW - timedelta(days=1, hours=8)
        finished = started + timedelta(minutes=12)
        run = self._run(
            wf, schedule=schedule, started_at=started, finished_at=finished, created_at=started
        )
        past = [e for e in self._events().events if e.kind == "run"]
        self.assertEqual(len(past), 1)
        event = past[0]
        self.assertEqual((event.start, event.end), (started, finished))
        self.assertEqual(
            (event.run_id, event.status, event.schedule_id), (run.id, "success", schedule.id)
        )
        self.assertEqual(event.schedule_name, "nightly")

    def test_running_run_has_no_end_and_falls_back_to_created_at(self) -> None:
        wf = self._workflow()
        created = NOW - timedelta(hours=2)
        self._run(wf, status="running", created_at=created)
        (event,) = [e for e in self._events().events if e.kind == "run"]
        self.assertEqual(event.start, created)
        self.assertIsNone(event.end)
        self.assertIsNone(event.schedule_id)  # older run, not linked to a schedule

    def test_manual_runs_are_not_shown(self) -> None:
        wf = self._workflow()
        self._run(wf, trigger_type="manual")
        self.assertEqual(self._events().events, [])

    def test_future_once_schedule_is_a_planned_point_without_end(self) -> None:
        wf = self._workflow()
        run_at = NOW + timedelta(days=2)
        self._schedule(wf, run_at=run_at)
        (event,) = self._events().events
        self.assertEqual(
            (event.kind, event.start, event.end, event.run_id), ("planned", run_at, None, None)
        )

    def test_once_schedule_that_already_fired_is_only_its_run(self) -> None:
        wf = self._workflow()
        self._schedule(wf, run_at=NOW - timedelta(days=1), enabled=False)
        self._schedule(wf, run_at=NOW - timedelta(days=2))  # past but still enabled: not planned
        self.assertEqual([e for e in self._events().events if e.kind == "planned"], [])

    def test_cron_schedule_expands_to_future_occurrences_only(self) -> None:
        wf = self._workflow()
        self._schedule(wf, schedule_type="cron", cron_expression="0 2 * * *")
        planned = [e for e in self._events().events if e.kind == "planned"]
        self.assertEqual(len(planned), 7)  # 16 Mar .. 22 Mar, 02:00 UTC
        self.assertTrue(all(e.start > NOW and e.end is None for e in planned))
        self.assertEqual(planned[0].start, datetime(2030, 3, 16, 2, tzinfo=UTC))

    def test_disabled_schedule_is_not_planned(self) -> None:
        wf = self._workflow()
        self._schedule(wf, schedule_type="cron", cron_expression="0 2 * * *", enabled=False)
        self.assertEqual(self._events().events, [])

    def test_invalid_cron_is_skipped(self) -> None:
        wf = self._workflow()
        self._schedule(wf, schedule_type="cron", cron_expression="not a cron")
        self.assertEqual(self._events().events, [])

    def test_frequent_cron_is_capped_and_flagged(self) -> None:
        wf = self._workflow()
        self._schedule(wf, schedule_type="cron", cron_expression="* * * * *")
        result = self._events()
        self.assertTrue(result.truncated)
        self.assertLessEqual(len(result.events), MAX_EVENTS_TOTAL)

    def test_private_workflow_of_another_user_is_hidden(self) -> None:
        bob = User(username="bob", password_hash="h", is_active=True)
        self.db.add(bob)
        self.db.commit()
        secret = self._workflow("secret", visibility="private", creator=bob.id)
        self._schedule(secret, run_at=NOW + timedelta(days=1))
        self._run(secret)
        self.assertEqual(self._events().events, [])

    def test_events_are_sorted_by_start(self) -> None:
        wf = self._workflow()
        self._schedule(wf, run_at=NOW + timedelta(days=3))
        self._schedule(wf, run_at=NOW + timedelta(days=1))
        self._run(wf)
        starts = [e.start for e in self._events().events]
        self.assertEqual(starts, sorted(starts))

    def test_range_must_be_ordered_and_bounded(self) -> None:
        with self.assertRaises(CalendarRangeError):
            self.service.schedule_calendar(self.user.id, END, START, now=NOW)
        with self.assertRaises(CalendarRangeError):
            self.service.schedule_calendar(
                self.user.id, START, START + MAX_RANGE + timedelta(days=1), now=NOW
            )


if __name__ == "__main__":
    unittest.main()

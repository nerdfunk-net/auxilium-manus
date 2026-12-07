"""DashboardService.runs_status_timeseries: runs per time bucket split by outcome."""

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

NOW = datetime(2030, 3, 15, 10, 30, tzinfo=UTC)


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


class RunsStatusTimeseriesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = _session()
        self.user = User(username="alice", password_hash="h", is_active=True)
        self.db.add(self.user)
        self.db.commit()
        self.service = DashboardService(self.db)

    def _workflow(self, visibility: str = "public", creator: int | None = None) -> Workflow:
        wf = Workflow(name="wf", creator_id=creator or self.user.id, visibility=visibility)
        self.db.add(wf)
        self.db.commit()
        return wf

    def _run(self, wf: Workflow, status: str, ago: timedelta) -> None:
        self.db.add(
            WorkflowRun(
                uuid=str(uuid.uuid4()), workflow_id=wf.id, status=status, created_at=NOW - ago
            )
        )
        self.db.commit()

    def _series(self, granularity: str = "day", range_: str = "7d"):
        return self.service.runs_status_timeseries(self.user.id, granularity, range_, now=NOW)

    def test_runs_are_split_by_outcome_in_their_bucket(self) -> None:
        wf = self._workflow()
        for status in ("success", "success", "failed", "cancelled"):
            self._run(wf, status, timedelta(hours=1))
        today = self._series().buckets[-1]
        self.assertEqual(today.bucket_start, datetime(2030, 3, 15, tzinfo=UTC))
        self.assertEqual(today.counts, {"success": 2, "failed": 1, "cancelled": 1, "active": 0})

    def test_pending_running_and_paused_count_as_active(self) -> None:
        wf = self._workflow()
        for status in ("pending", "running", "paused"):
            self._run(wf, status, timedelta(hours=1))
        self.assertEqual(self._series().buckets[-1].counts["active"], 3)

    def test_unknown_status_is_not_dropped(self) -> None:
        wf = self._workflow()
        self._run(wf, "weird", timedelta(hours=1))
        counts = self._series().buckets[-1].counts
        self.assertEqual(sum(counts.values()), 1)

    def test_empty_buckets_are_filled_with_zeros(self) -> None:
        series = self._series()
        self.assertEqual(len(series.buckets), 8)
        self.assertTrue(all(sum(b.counts.values()) == 0 for b in series.buckets))
        self.assertEqual(
            set(series.buckets[0].counts), {"success", "failed", "cancelled", "active"}
        )

    def test_runs_outside_the_range_are_ignored(self) -> None:
        wf = self._workflow()
        self._run(wf, "success", timedelta(days=40))
        self.assertTrue(all(sum(b.counts.values()) == 0 for b in self._series().buckets))

    def test_private_workflow_of_another_user_is_hidden(self) -> None:
        bob = User(username="bob", password_hash="h", is_active=True)
        self.db.add(bob)
        self.db.commit()
        self._run(self._workflow("private", bob.id), "failed", timedelta(hours=1))
        self.assertEqual(self._series().buckets[-1].counts["failed"], 0)


if __name__ == "__main__":
    unittest.main()

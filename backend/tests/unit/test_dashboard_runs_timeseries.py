"""DashboardService.runs_timeseries: bucketing, empty-bucket fill, visibility, "Other" fold."""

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
from services.dashboard.dashboard_service import DashboardService, _bucket_start

NOW = datetime(2030, 3, 15, 10, 30, tzinfo=UTC)  # a Friday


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


def _user(db: Session, name: str) -> User:
    user = User(username=name, password_hash="h", is_active=True)
    db.add(user)
    db.commit()
    return user


def _workflow(db: Session, name: str, creator_id: int, visibility: str = "public") -> Workflow:
    wf = Workflow(name=name, creator_id=creator_id, visibility=visibility)
    db.add(wf)
    db.commit()
    return wf


def _run(db: Session, wf: Workflow, at: datetime) -> None:
    db.add(WorkflowRun(uuid=str(uuid.uuid4()), workflow_id=wf.id, created_at=at))
    db.commit()


class BucketStartTests(unittest.TestCase):
    def test_boundaries(self) -> None:
        self.assertEqual(_bucket_start(NOW, "hour"), datetime(2030, 3, 15, 10, tzinfo=UTC))
        self.assertEqual(_bucket_start(NOW, "day"), datetime(2030, 3, 15, tzinfo=UTC))
        self.assertEqual(_bucket_start(NOW, "week"), datetime(2030, 3, 11, tzinfo=UTC))  # Monday
        self.assertEqual(_bucket_start(NOW, "month"), datetime(2030, 3, 1, tzinfo=UTC))


class RunsTimeseriesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = _session()
        self.user = _user(self.db, "alice")
        self.service = DashboardService(self.db)

    def test_two_runs_same_bucket_are_summed_per_workflow(self) -> None:
        backup = _workflow(self.db, "backup", self.user.id)
        _run(self.db, backup, NOW - timedelta(hours=1))
        _run(self.db, backup, NOW - timedelta(hours=2))
        resp = self.service.runs_timeseries(self.user.id, "day", "7d", now=NOW)
        today = next(b for b in resp.buckets if b.bucket_start == datetime(2030, 3, 15, tzinfo=UTC))
        self.assertEqual(today.counts, {backup.id: 2})
        self.assertEqual([w.workflow_id for w in resp.workflows], [backup.id])

    def test_empty_buckets_are_filled_and_axis_is_continuous(self) -> None:
        resp = self.service.runs_timeseries(self.user.id, "day", "7d", now=NOW)
        starts = [b.bucket_start for b in resp.buckets]
        self.assertEqual(len(starts), 8)  # 7 days back + today
        self.assertTrue(
            all(b - a == timedelta(days=1) for a, b in zip(starts, starts[1:], strict=False))
        )
        self.assertTrue(all(b.counts == {} for b in resp.buckets))

    def test_private_workflow_of_another_user_is_hidden(self) -> None:
        bob = _user(self.db, "bob")
        secret = _workflow(self.db, "secret", bob.id, visibility="private")
        _run(self.db, secret, NOW - timedelta(hours=1))
        resp = self.service.runs_timeseries(self.user.id, "day", "7d", now=NOW)
        self.assertEqual(resp.workflows, [])

    def test_runs_outside_range_are_ignored(self) -> None:
        wf = _workflow(self.db, "old", self.user.id)
        _run(self.db, wf, NOW - timedelta(days=40))
        resp = self.service.runs_timeseries(self.user.id, "day", "30d", now=NOW)
        self.assertEqual(resp.workflows, [])

    def test_more_than_eight_workflows_fold_the_tail_into_other(self) -> None:
        for i in range(10):
            wf = _workflow(self.db, f"wf{i}", self.user.id)
            for _ in range(10 - i):  # wf0 has the most runs
                _run(self.db, wf, NOW - timedelta(hours=1))
        resp = self.service.runs_timeseries(self.user.id, "day", "7d", now=NOW)
        self.assertEqual(len(resp.workflows), 8)
        self.assertEqual(resp.workflows[-1].workflow_id, 0)
        self.assertEqual(resp.workflows[-1].workflow_name, "Other")
        today = resp.buckets[-1]
        self.assertEqual(today.counts[0], 3 + 2 + 1)  # wf7, wf8, wf9
        self.assertEqual(sum(today.counts.values()), sum(range(1, 11)))

    def test_month_granularity_steps_calendar_months(self) -> None:
        resp = self.service.runs_timeseries(self.user.id, "month", "90d", now=NOW)
        self.assertEqual(
            [b.bucket_start for b in resp.buckets],
            [
                datetime(2029, 12, 1, tzinfo=UTC),
                datetime(2030, 1, 1, tzinfo=UTC),
                datetime(2030, 2, 1, tzinfo=UTC),
                datetime(2030, 3, 1, tzinfo=UTC),
            ],
        )


if __name__ == "__main__":
    unittest.main()

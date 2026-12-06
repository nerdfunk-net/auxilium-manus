"""DashboardService.run_kpis: current vs previous window counts, visibility, schedules."""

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


class RunKpisTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = _session()
        self.user = User(username="alice", password_hash="h", is_active=True)
        self.db.add(self.user)
        self.db.commit()
        self.service = DashboardService(self.db)

    def _workflow(self, name: str, visibility: str = "public", creator: int | None = None):
        wf = Workflow(name=name, creator_id=creator or self.user.id, visibility=visibility)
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

    def test_counts_current_and_previous_window(self) -> None:
        a, b = self._workflow("a"), self._workflow("b")
        self._run(a, "success", timedelta(days=1))
        self._run(a, "success", timedelta(days=2))
        self._run(b, "failed", timedelta(days=3))
        self._run(b, "success", timedelta(days=10))  # previous window (7-14 days ago)
        self._run(b, "failed", timedelta(days=20))  # outside both
        kpis = self.service.run_kpis(self.user.id, "7d", now=NOW)
        self.assertEqual(
            (kpis.current.total, kpis.current.success, kpis.current.failed, kpis.current.workflows),
            (3, 2, 1, 2),
        )
        self.assertEqual(
            (
                kpis.previous.total,
                kpis.previous.success,
                kpis.previous.failed,
                kpis.previous.workflows,
            ),
            (1, 1, 0, 1),
        )

    def test_other_users_private_workflow_is_excluded(self) -> None:
        bob = User(username="bob", password_hash="h", is_active=True)
        self.db.add(bob)
        self.db.commit()
        secret = self._workflow("secret", visibility="private", creator=bob.id)
        self._run(secret, "failed", timedelta(days=1))
        kpis = self.service.run_kpis(self.user.id, "7d", now=NOW)
        self.assertEqual(kpis.current.total, 0)

    def test_active_schedules_counts_enabled_visible_schedules(self) -> None:
        wf = self._workflow("a")
        for enabled in (True, True, False):
            self.db.add(
                WorkflowSchedule(
                    workflow_id=wf.id,
                    uuid=str(uuid.uuid4()),
                    schedule_type="once",
                    run_at=NOW + timedelta(days=1),
                    enabled=enabled,
                )
            )
        self.db.commit()
        self.assertEqual(self.service.run_kpis(self.user.id, "7d", now=NOW).active_schedules, 2)


if __name__ == "__main__":
    unittest.main()

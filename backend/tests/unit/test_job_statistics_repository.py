"""Tests for JobStatisticsRepository."""

from __future__ import annotations

import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.models.base import Base
from core.models.job_statistics import JobStatistic
from core.models.workflows import Workflow
from repositories.job_statistics_repository import JobStatisticsRepository


class JobStatisticsRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine, tables=[Workflow.__table__, JobStatistic.__table__])
        self.addCleanup(engine.dispose)
        Session = sessionmaker(bind=engine)
        self.db = Session()
        self.addCleanup(self.db.close)
        self.repo = JobStatisticsRepository(self.db)

    def _workflow(self, *, name: str, visibility: str, creator_id: int) -> Workflow:
        workflow = Workflow(name=name, visibility=visibility, creator_id=creator_id)
        self.db.add(workflow)
        self.db.commit()
        self.db.refresh(workflow)
        return workflow

    def test_create_batch_inserts_rows(self) -> None:
        rows = [
            {
                "run_id": 1,
                "node_id": "collect-statistics-1",
                "workflow_id": 42,
                "workflow_name": "Get Backups",
                "device_name": "router1",
                "result": "success",
            },
            {
                "run_id": 1,
                "node_id": "collect-statistics-2",
                "workflow_id": 42,
                "workflow_name": "Get Backups",
                "device_name": "router2",
                "result": "failed",
            },
        ]
        created = self.repo.create_batch(rows)
        self.assertEqual(len(created), 2)
        self.assertTrue(all(stat.id is not None for stat in created))

    def test_replace_for_node_is_idempotent(self) -> None:
        def rows(*names: str) -> list[dict]:
            return [
                {
                    "run_id": 1,
                    "node_id": "n1",
                    "workflow_id": 42,
                    "workflow_name": "wf",
                    "device_name": name,
                    "result": "success",
                }
                for name in names
            ]

        self.repo.replace_for_node(run_id=1, node_id="n1", rows=rows("a", "b"))
        # A retry of the same node, and a fan-out sibling writing other devices.
        self.repo.replace_for_node(run_id=1, node_id="n1", rows=rows("a", "b"))
        self.repo.replace_for_node(run_id=1, node_id="n1", rows=rows("c"))

        from sqlalchemy import select

        names = sorted(self.db.scalars(select(JobStatistic.device_name)))
        self.assertEqual(names, ["a", "b", "c"])

    def test_get_latest_run_id_picks_max(self) -> None:
        self.repo.create_batch(
            [
                {
                    "run_id": 5,
                    "node_id": "n1",
                    "workflow_id": 1,
                    "workflow_name": "Job A",
                    "device_name": "r1",
                    "result": "success",
                },
                {
                    "run_id": 9,
                    "node_id": "n1",
                    "workflow_id": 1,
                    "workflow_name": "Job A",
                    "device_name": "r1",
                    "result": "success",
                },
            ]
        )
        self.assertEqual(self.repo.get_latest_run_id(1), 9)
        self.assertIsNone(self.repo.get_latest_run_id(999))

    def test_get_run_counts_groups_by_result(self) -> None:
        self.repo.create_batch(
            [
                {
                    "run_id": 7,
                    "node_id": "n-success",
                    "workflow_id": 1,
                    "workflow_name": "Job A",
                    "device_name": "r1",
                    "result": "success",
                },
                {
                    "run_id": 7,
                    "node_id": "n-success",
                    "workflow_id": 1,
                    "workflow_name": "Job A",
                    "device_name": "r2",
                    "result": "success",
                },
                {
                    "run_id": 7,
                    "node_id": "n-failed",
                    "workflow_id": 1,
                    "workflow_name": "Job A",
                    "device_name": "r3",
                    "result": "failed",
                },
            ]
        )
        success_count, failed_count = self.repo.get_run_counts(7)
        self.assertEqual((success_count, failed_count), (2, 1))
        self.assertEqual(self.repo.get_run_counts(999), (0, 0))

    def test_get_run_created_at_returns_earliest_row(self) -> None:
        self.repo.create_batch(
            [
                {
                    "run_id": 3,
                    "node_id": "n1",
                    "workflow_id": 1,
                    "workflow_name": "Job A",
                    "device_name": "r1",
                    "result": "success",
                }
            ]
        )
        self.assertIsNotNone(self.repo.get_run_created_at(3))
        self.assertIsNone(self.repo.get_run_created_at(999))

    def test_list_latest_statistic_summaries_visibility_filtering(self) -> None:
        public_wf = self._workflow(name="Public Job", visibility="public", creator_id=1)
        own_private_wf = self._workflow(name="My Private Job", visibility="private", creator_id=2)
        other_private_wf = self._workflow(
            name="Someone Else's Job", visibility="private", creator_id=3
        )

        for wf in (public_wf, own_private_wf, other_private_wf):
            self.repo.create_batch(
                [
                    {
                        "run_id": wf.id,
                        "node_id": "n1",
                        "workflow_id": wf.id,
                        "workflow_name": wf.name,
                        "device_name": "r1",
                        "result": "success",
                    }
                ]
            )

        visible = self.repo.list_latest_statistic_summaries(user_id=2)
        visible_ids = {row.workflow_id for row in visible}
        self.assertEqual(visible_ids, {public_wf.id, own_private_wf.id})

    def test_list_latest_statistic_summaries_excludes_workflows_without_stats(self) -> None:
        self._workflow(name="No stats yet", visibility="public", creator_id=1)
        self.assertEqual(self.repo.list_latest_statistic_summaries(user_id=1), [])

    def _stat_row(self, *, run_id: int, statistic: str, result: str, device: str) -> dict:
        return {
            "run_id": run_id,
            "node_id": f"n-{statistic or 'none'}-{result}",
            "workflow_id": 1,
            "workflow_name": "Job A",
            "statistic_name": statistic,
            "device_name": device,
            "result": result,
        }

    def test_statistics_are_counted_separately_within_one_run(self) -> None:
        self.repo.create_batch(
            [
                self._stat_row(run_id=4, statistic="Backup", result="success", device="r1"),
                self._stat_row(run_id=4, statistic="Backup", result="failed", device="r2"),
                self._stat_row(run_id=4, statistic="CheckMK", result="success", device="r1"),
                self._stat_row(run_id=4, statistic="", result="failed", device="r3"),
            ]
        )
        self.assertEqual(self.repo.get_run_counts(4, "Backup"), (1, 1))
        self.assertEqual(self.repo.get_run_counts(4, "CheckMK"), (1, 0))
        self.assertEqual(self.repo.get_run_counts(4, ""), (0, 1))
        self.assertEqual(self.repo.get_run_counts(4), (2, 2))

    def test_latest_run_is_per_statistic(self) -> None:
        self.repo.create_batch(
            [
                self._stat_row(run_id=4, statistic="Backup", result="success", device="r1"),
                self._stat_row(run_id=4, statistic="CheckMK", result="success", device="r1"),
                self._stat_row(run_id=8, statistic="Backup", result="success", device="r1"),
            ]
        )
        self.assertEqual(self.repo.get_latest_run_id(1, "Backup"), 8)
        self.assertEqual(self.repo.get_latest_run_id(1, "CheckMK"), 4)
        self.assertEqual(self.repo.get_latest_run_id(1), 8)
        self.assertIsNone(self.repo.get_latest_run_id(1, "Unknown"))

    def test_list_latest_statistic_summaries_has_counts_per_name_and_latest_run(self) -> None:
        self._workflow(name="Job A", visibility="public", creator_id=1)
        self.repo.create_batch(
            [
                self._stat_row(run_id=1, statistic="Backup", result="failed", device="r1"),
                self._stat_row(run_id=2, statistic="Backup", result="success", device="r1"),
                self._stat_row(run_id=2, statistic="Backup", result="failed", device="r2"),
                self._stat_row(run_id=1, statistic="", result="success", device="r1"),
            ]
        )
        by_name = {
            row.statistic: row for row in self.repo.list_latest_statistic_summaries(user_id=1)
        }
        self.assertEqual(set(by_name), {"", "Backup"})
        self.assertEqual(
            (by_name["Backup"].latest_run_id, by_name["Backup"].success_count),
            (2, 1),
        )
        self.assertEqual(by_name["Backup"].failed_count, 1)
        self.assertEqual((by_name[""].latest_run_id, by_name[""].success_count), (1, 1))
        self.assertIsNotNone(by_name[""].latest_run_created_at)


if __name__ == "__main__":
    unittest.main()

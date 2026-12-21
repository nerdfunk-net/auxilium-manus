from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from core.models.job_statistics import JobStatistic
from core.models.workflows import Workflow


@dataclass(frozen=True)
class StatisticSummary:
    """The latest run of one statistic of one workflow, with its counts."""

    workflow_id: int
    workflow_name: str
    workflow_visibility: str
    statistic: str
    latest_run_id: int
    latest_run_created_at: datetime
    success_count: int
    failed_count: int


class JobStatisticsRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def create_batch(self, rows: list[dict[str, Any]]) -> list[JobStatistic]:
        stats = [JobStatistic(**row) for row in rows]
        self.db.add_all(stats)
        self.db.commit()
        for stat in stats:
            self.db.refresh(stat)
        return stats

    def replace_for_node(
        self, *, run_id: int, node_id: str, rows: list[dict[str, Any]]
    ) -> list[JobStatistic]:
        """Idempotent per (run, node, device): the earlier rows of the devices in ``rows`` are
        replaced in one transaction, so a Hatchet retry or a re-run of the node does not double
        them. Rows of other devices of the same node (fan-out children) are left alone. A failed
        write is rolled back."""
        device_names = [row["device_name"] for row in rows]
        try:
            self.db.execute(
                delete(JobStatistic).where(
                    JobStatistic.run_id == run_id,
                    JobStatistic.node_id == node_id,
                    JobStatistic.device_name.in_(device_names),
                )
            )
            stats = [JobStatistic(**row) for row in rows]
            self.db.add_all(stats)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        for stat in stats:
            self.db.refresh(stat)
        return stats

    def list_latest_statistic_summaries(self, user_id: int) -> list[StatisticSummary]:
        """One summary per (workflow, statistic) of the workflows visible to ``user_id``
        (public or created by them): the latest run that recorded that statistic, its
        success / failed counts and the run's first timestamp. Three queries in all,
        however many pairs there are. Name/visibility come from the live Workflow row
        (not the denormalized snapshot on JobStatistic); ``statistic`` is "" for rows
        recorded without a name."""
        latest = self.db.execute(
            select(
                Workflow.id,
                Workflow.name,
                Workflow.visibility,
                JobStatistic.statistic_name,
                func.max(JobStatistic.run_id),
            )
            .join(JobStatistic, JobStatistic.workflow_id == Workflow.id)
            .where(or_(Workflow.visibility == "public", Workflow.creator_id == user_id))
            .group_by(Workflow.id, Workflow.name, Workflow.visibility, JobStatistic.statistic_name)
            .order_by(Workflow.name, JobStatistic.statistic_name)
        ).all()
        run_ids = {row[4] for row in latest}
        if not run_ids:
            return []
        counts: dict[tuple[int, str, str], int] = {
            (run_id, statistic, result): count
            for run_id, statistic, result, count in self.db.execute(
                select(
                    JobStatistic.run_id,
                    JobStatistic.statistic_name,
                    JobStatistic.result,
                    func.count(),
                )
                .where(JobStatistic.run_id.in_(run_ids))
                .group_by(JobStatistic.run_id, JobStatistic.statistic_name, JobStatistic.result)
            )
        }
        created = dict(
            self.db.execute(
                select(JobStatistic.run_id, func.min(JobStatistic.created_at))
                .where(JobStatistic.run_id.in_(run_ids))
                .group_by(JobStatistic.run_id)
            ).all()
        )
        return [
            StatisticSummary(
                workflow_id=workflow_id,
                workflow_name=name,
                workflow_visibility=visibility,
                statistic=statistic,
                latest_run_id=run_id,
                latest_run_created_at=created[run_id],
                success_count=counts.get((run_id, statistic, "success"), 0),
                failed_count=counts.get((run_id, statistic, "failed"), 0),
            )
            for workflow_id, name, visibility, statistic, run_id in latest
        ]

    def get_latest_run_id(self, workflow_id: int, statistic: str | None = None) -> int | None:
        """Newest run of the workflow that recorded ``statistic`` (None = any statistic)."""
        stmt = select(func.max(JobStatistic.run_id)).where(JobStatistic.workflow_id == workflow_id)
        if statistic is not None:
            stmt = stmt.where(JobStatistic.statistic_name == statistic)
        return self.db.scalar(stmt)

    def get_run_counts(self, run_id: int, statistic: str | None = None) -> tuple[int, int]:
        stmt = select(JobStatistic.result, func.count()).where(JobStatistic.run_id == run_id)
        if statistic is not None:
            stmt = stmt.where(JobStatistic.statistic_name == statistic)
        counts = {
            result: count for result, count in self.db.execute(stmt.group_by(JobStatistic.result))
        }
        return counts.get("success", 0), counts.get("failed", 0)

    def get_run_created_at(self, run_id: int) -> datetime | None:
        stmt = select(func.min(JobStatistic.created_at)).where(JobStatistic.run_id == run_id)
        return self.db.scalar(stmt)

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from core.models.base import Base


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    uuid: Mapped[str] = mapped_column(String(36), unique=True, nullable=False, index=True)
    workflow_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False, index=True
    )
    triggered_by_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # pending | running | paused | success | failed | cancelled
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    # manual | scheduled | webhook | workflow (started by another run's start-workflow step)
    trigger_type: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    # node_id awaiting approval while status == "paused" (Wait & Run)
    current_node_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # latest engine-authored narration for a Wait & Run pause/resume
    debug_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Wait & Run: populated while a fan-out run is between approval batches.
    # None on non-approval runs and cleared when the run reaches a terminal status.
    approval_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    device_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Resolved values for the workflow's declared static_attributes (defaults
    # filled in) at the time this run was triggered.
    run_inputs: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    hatchet_run_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    # Set when this run is a *deploy run* dispatched by a ChangeRequest approval
    # (see doc/CICD_PIPELINE.md). Drives status reconciliation of the change request.
    #
    # change_requests.source_run_id/deploy_run_id reference workflow_runs.id,
    # so this column's FK back to change_requests.id forms a table-level
    # cycle. use_alter=True (with an explicit name, required by every
    # dialect's ALTER TABLE ADD CONSTRAINT) tells SQLAlchemy to emit this
    # constraint separately, after both tables exist, instead of inline in
    # CREATE TABLE — see AutoSchemaMigration.create_missing_tables.
    change_request_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "change_requests.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_workflow_runs_change_request_id",
        ),
        nullable=True,
        index=True,
    )
    # Set when a step of another run (start-workflow) started this run. Drives the recursion
    # guard and cancelling children with their parent; SET NULL keeps a child when the
    # parent run is purged.
    parent_run_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("workflow_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # The schedule that fired this run (cron / one-time fire and "Run now"); NULL for runs
    # started otherwise and for scheduled runs from before this column existed. SET NULL keeps
    # the run when its schedule is deleted. Drives the schedule calendar (doc/SCHEDULES.md).
    schedule_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("workflow_schedules.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Workflow ids of every run above this one, root first, copied from the parent when the run
    # is started. ``parent_run_id`` is cleared when a finished ancestor is deleted or purged, so
    # the recursion guard (no workflow twice in a chain, limited depth) reads this list instead.
    ancestor_workflow_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # The step whose output Ask the Net may read as this run's result: what the release designated
    # when the run was started (a later re-release must not change what an older run answers).
    ai_result_node_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    # configuration | execution | internal — see step_runner.classify_step_exception
    error_category: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # correlates this failure with the full traceback in worker logs
    error_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # The runs list pages by (workflow, newest first).
    __table_args__ = (Index("idx_workflow_runs_workflow_created", "workflow_id", "created_at"),)


class WorkflowStepResult(Base):
    __tablename__ = "workflow_step_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("workflow_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    step_node_id: Mapped[str] = mapped_column(String(255), nullable=False)
    step_type: Mapped[str] = mapped_column(String(100), nullable=False)
    step_name: Mapped[str] = mapped_column(String(255), nullable=False)
    # pending | running | success | partial | failed | skipped
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    output: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    # configuration | execution | internal — see step_runner.classify_step_exception
    error_category: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # correlates this failure with the full traceback in worker logs
    error_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # Structured, non-sensitive cause of a step-level failure (models.failure.FailureInfo as
    # JSON). Device-level causes live on each DeviceError inside ``output``.
    failure: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Backs the runs list's "skipped" filter (EXISTS over a run's step results).
    __table_args__ = (
        Index("idx_step_results_run_status", "run_id", "status"),
        # one row per node per run: two overlapping deliveries cannot both walk the graph (C1-16)
        Index("uq_step_results_run_node", "run_id", "step_node_id", unique=True),
    )


class WorkflowRunDeviceGroup(Base):
    """Live progress of one fan-out child (``DeviceGroupExecution``).

    Children run the downstream subgraph without writing ``WorkflowStepResult``
    rows (the parent aggregates them at the end), so this table is what lets the
    UI show which step each device group is on while the children are running.
    """

    __tablename__ = "workflow_run_device_groups"
    __table_args__ = (UniqueConstraint("run_id", "child_index", name="uq_run_device_group"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("workflow_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    child_index: Mapped[int] = mapped_column(Integer, nullable=False)
    device_names: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # pending | running | success | partial | failed
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    # node_id -> running | success | failed | skipped
    node_states: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class WorkflowRunEvent(Base):
    """Append-only live event for a run (connect attempts, retries, failures).

    A step is one ``running`` row until it finishes, so per-device attempts that
    only reached the worker log become visible here. Read incrementally by the
    UI via ``id`` (``GET /runs/{id}/events?after_id=``). Capped per run — see
    ``repositories.run_event_repository.MAX_EVENTS_PER_RUN``.
    """

    __tablename__ = "workflow_run_events"
    __table_args__ = (Index("ix_workflow_run_events_run_id_id", "run_id", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("workflow_runs.id", ondelete="CASCADE"), nullable=False
    )
    step_node_id: Mapped[str] = mapped_column(String(255), nullable=False)
    # fan-out child that emitted the event; None for the parent run's own steps
    child_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    device_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # info | warning | error
    level: Mapped[str] = mapped_column(String(10), nullable=False, default="info")
    # connect_attempt | connected | connect_retry | connect_failed | setup_rejected |
    # auth_failed | truncated
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

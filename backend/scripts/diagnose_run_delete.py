#!/usr/bin/env python3
"""Find out why deleting one workflow run is slow. READ-ONLY: nothing is deleted.

``RunService.delete_run`` does three things; this script times each of them for one finished run:

  1. the database delete (the FK cascades included). It runs ``EXPLAIN ANALYZE DELETE`` inside a
     transaction that is always rolled back, so the row stays, and PostgreSQL reports the time of
     every foreign-key trigger (a missing index shows up as one slow ``Trigger for constraint``);
  2. the artifact scan (``FilesystemArtifactService.delete_for_run``: every ``*.meta.json`` of
     ``{DATA_DIRECTORY}/artifacts`` is read), timed exactly as the real code reads it, without
     the delete;
  3. the log-attribute directory of the run (counted, not removed).

It also lists transactions that sit "idle in transaction" (they can hold a lock the delete
waits on).

Usage (from backend/, with the project venv and the production .env):
  python scripts/diagnose_run_delete.py                  # newest finished run
  python scripts/diagnose_run_delete.py --run-id 123
  python scripts/diagnose_run_delete.py --repeat 3       # shows cold versus warm file cache
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from sqlalchemy import delete, func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from core.config import settings  # noqa: E402
from core.database import SessionLocal  # noqa: E402
from core.models import WorkflowRun  # noqa: E402
from services.artifacts.filesystem_artifact_service import FilesystemArtifactService  # noqa: E402
from services.execution.log_attribute_files import log_attributes_root  # noqa: E402
from services.execution.run_service import TERMINAL_RUN_STATUSES  # noqa: E402

_ACTIVITY_SQL = (
    "SELECT pid, state, now() - xact_start AS xact_age, left(query, 80) "
    "FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid() "
    "AND state = 'idle in transaction' ORDER BY xact_start"
)
_SIZES_SQL = (
    "SELECT c.relname, c.reltuples::bigint AS approx_rows, "
    "pg_size_pretty(pg_total_relation_size(c.oid)) AS total_size "
    "FROM pg_class c WHERE c.relkind = 'r' AND c.relname IN "
    "('workflow_runs','workflow_step_results','workflow_run_events',"
    "'workflow_run_device_groups','notifications','job_statistics','change_requests',"
    "'report_data_records') ORDER BY pg_total_relation_size(c.oid) DESC"
)


def _timed(label: str, func_: Callable[[], object]) -> object:
    start = time.perf_counter()
    result = func_()
    print(f"  {label}: {time.perf_counter() - start:.3f} s")
    return result


def _pick_run(db: Session, run_id: int | None) -> WorkflowRun:
    stmt = select(WorkflowRun)
    if run_id is not None:
        stmt = stmt.where(WorkflowRun.id == run_id)
    else:
        stmt = (
            stmt.where(WorkflowRun.status.in_(TERMINAL_RUN_STATUSES))
            .order_by(WorkflowRun.id.desc())
            .limit(1)
        )
    run = db.execute(stmt).scalars().first()
    if run is None:
        sys.exit("No matching run found.")
    return run


def _print_rows(title: str, rows: Sequence[Sequence[object]]) -> None:
    print(title)
    if not rows:
        print("  (none)")
    for row in rows:
        print("  " + " | ".join(str(value) for value in row))


def _database_part(db: Session, run: WorkflowRun) -> None:
    print("\n[1] Database")
    print(f"  runs in table: {db.scalar(select(func.count()).select_from(WorkflowRun))}")
    connection = db.connection()
    _print_rows(
        "  table sizes:",
        connection.exec_driver_sql(_SIZES_SQL).fetchall(),
    )
    _print_rows(
        "  transactions idle in transaction (possible lock holders):",
        connection.exec_driver_sql(_ACTIVITY_SQL).fetchall(),
    )
    # The DELETE and its EXPLAIN ANALYZE both run inside this transaction and are rolled back.
    try:
        _timed(
            "plain DELETE (rolled back)",
            lambda: db.execute(delete(WorkflowRun).where(WorkflowRun.id == run.id)),
        )
    finally:
        db.rollback()
    try:
        plan = db.connection().exec_driver_sql(
            "EXPLAIN (ANALYZE, BUFFERS) DELETE FROM workflow_runs WHERE id = %s", (int(run.id),)
        )
        print("  EXPLAIN ANALYZE (look for slow 'Trigger for constraint' lines):")
        for (line,) in plan.fetchall():
            print(f"    {line}")
    finally:
        db.rollback()


def _artifact_part(run: WorkflowRun) -> None:
    print("\n[2] Artifact scan")
    service = FilesystemArtifactService(settings.data_directory)
    artifacts_dir = settings.data_directory / "artifacts"
    print(f"  directory: {artifacts_dir}")
    metas = _timed("glob *.meta.json", lambda: list(artifacts_dir.glob("*.meta.json")))
    assert isinstance(metas, list)
    print(f"  meta files: {len(metas)}")

    def scan() -> int:
        hits = 0
        for meta_path in metas:
            meta = service.read_meta(meta_path.name.removesuffix(".meta.json"))
            if meta is not None and meta.get("run_id") == run.uuid:
                hits += 1
        return hits

    hits = _timed("read + compare every meta (what delete_for_run does)", scan)
    print(f"  artifacts of this run: {hits}")


def _log_attribute_part(run: WorkflowRun) -> None:
    print("\n[3] Log-attribute directory")
    target = log_attributes_root() / str(run.workflow_id) / run.uuid
    if not target.is_dir():
        print(f"  none ({target})")
        return
    count = _timed("count files", lambda: sum(1 for p in target.rglob("*") if p.is_file()))
    print(f"  files: {count} in {target}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Time the parts of a run delete (read-only).")
    parser.add_argument("--run-id", type=int, default=None, help="Run id (default: newest done)")
    parser.add_argument("--repeat", type=int, default=1, help="Repeat the artifact scan N times")
    args = parser.parse_args()

    with SessionLocal() as db:
        run = _pick_run(db, args.run_id)
        print(f"Run {run.id} (uuid {run.uuid}, workflow {run.workflow_id}, status {run.status})")
        _database_part(db, run)
        run_id, run_uuid, workflow_id = run.id, run.uuid, run.workflow_id
    probe = WorkflowRun(id=run_id, uuid=run_uuid, workflow_id=workflow_id)
    for attempt in range(1, max(args.repeat, 1) + 1):
        print(f"\n--- artifact pass {attempt} ---" if args.repeat > 1 else "")
        _artifact_part(probe)
    _log_attribute_part(probe)
    print("\nDone. Nothing was deleted.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Strip canvas fields the builder does not store from every stored workflow.

Workflows saved before the canvas allow-list (models/workflow_canvas.py) may carry fields such as
``domAttributes`` or ``style`` that React Flow spreads onto the DOM. The builder drops them on
load, but the database still holds them; this removes them at rest.

Usage (from backend/, project venv active, against the database in backend/.env):

    python scripts/strip_canvas_fields.py              # dry run: report only
    python scripts/strip_canvas_fields.py --apply      # write the cleaned canvases

Only ``canvas_nodes`` and ``canvas_edges`` change. ``updated_at`` is left alone, so an open editor
gets no spurious save conflict. A workflow released for Ask the Net whose canvas changes stops
matching its release stamp (the stamp hashes the canvas), so the release no longer counts until it
is released again; those workflows are listed. A version-controlled workflow keeps the old file in
git until its next save; restoring that version goes through the same allow-list.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from sqlalchemy import select, update  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from core.database import SessionLocal  # noqa: E402
from core.models.workflows import Workflow  # noqa: E402
from models.workflow_canvas import strip_stored_edges, strip_stored_nodes  # noqa: E402


def strip_workflows(db: Session, *, apply: bool) -> list[tuple[int, str, bool]]:
    """Return ``(id, name, ai_released)`` of every workflow whose canvas changes."""
    changed: list[tuple[int, str, bool]] = []
    rows = db.execute(
        select(
            Workflow.id,
            Workflow.name,
            Workflow.ai_released,
            Workflow.canvas_nodes,
            Workflow.canvas_edges,
        )
    ).all()
    for wf_id, name, released, nodes, edges in rows:
        new_nodes = strip_stored_nodes(nodes)
        new_edges = strip_stored_edges(edges)
        if new_nodes == nodes and new_edges == edges:
            continue
        changed.append((wf_id, name, bool(released)))
        if apply:
            # updated_at=updated_at keeps the column from its onupdate bump.
            db.execute(
                update(Workflow)
                .where(Workflow.id == wf_id)
                .values(
                    canvas_nodes=new_nodes,
                    canvas_edges=new_edges,
                    updated_at=Workflow.updated_at,
                )
            )
    if apply:
        db.commit()
    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--apply", action="store_true", help="Write the changes (default: dry run)."
    )
    args = parser.parse_args()
    with SessionLocal() as db:
        changed = strip_workflows(db, apply=args.apply)
    verb = "Cleaned" if args.apply else "Would clean"
    print(f"{verb} {len(changed)} workflow(s).")
    for wf_id, name, released in changed:
        print(
            f"  {wf_id}: {name}"
            + ("  [released for Ask the Net: release no longer matches]" if released else "")
        )
    if changed and not args.apply:
        print("Dry run: nothing written. Re-run with --apply.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

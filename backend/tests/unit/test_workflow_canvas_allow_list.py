"""Canvas allow-list: API models and the repair script (doc/OPEN_TODOS.md, stored canvas JSON)."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.models.base import Base
from core.models.users import User
from core.models.workflows import Workflow
from models.workflows import WorkflowCreate, WorkflowUpdate
from scripts.strip_canvas_fields import strip_workflows

DIRTY_NODE = {
    "id": "n1",
    "type": "step",
    "position": {"x": 1, "y": 2},
    "data": {"kind": "x", "pluginConfig": {"a": 1}},
    "width": 800,
    "style": {"width": 800, "background": "url(http://evil)"},
    "domAttributes": {"dangerouslySetInnerHTML": {"__html": "<img onerror=x>"}},
    "className": "c",
    "dragging": False,
}
DIRTY_EDGE = {
    "id": "e1",
    "source": "n1",
    "target": "n2",
    "sourceHandle": "success",
    "domAttributes": {"onClick": "x"},
    "style": {"x": 1},
    "zIndex": 3,
}


class ModelTests(unittest.TestCase):
    def test_create_and_update_drop_unknown_fields(self) -> None:
        for model in (
            WorkflowCreate(name="w", canvas_nodes=[DIRTY_NODE], canvas_edges=[DIRTY_EDGE]),
            WorkflowUpdate(canvas_nodes=[DIRTY_NODE], canvas_edges=[DIRTY_EDGE]),
        ):
            node, edge = model.canvas_nodes[0], model.canvas_edges[0]
            self.assertEqual(
                node,
                {
                    "id": "n1",
                    "type": "step",
                    "position": {"x": 1, "y": 2},
                    "data": {"kind": "x", "pluginConfig": {"a": 1}},
                    "width": 800,
                    "style": {"width": 800},
                },
            )
            self.assertEqual(
                edge, {"id": "e1", "source": "n1", "target": "n2", "sourceHandle": "success"}
            )

    def test_clean_canvas_round_trips_unchanged(self) -> None:
        clean = {
            "id": "n",
            "type": "step",
            "position": {"x": 1.5, "y": 2},
            "data": {"k": 1},
            "measured": {"width": 10, "height": 5},
            "selected": False,
            "zIndex": 1,
            "width": 800,
        }
        self.assertEqual(WorkflowUpdate(canvas_nodes=[clean]).canvas_nodes, [clean])
        self.assertIsInstance(WorkflowUpdate(canvas_nodes=[clean]).canvas_nodes[0]["width"], int)

    def test_style_without_a_numeric_size_is_dropped(self) -> None:
        node = {"id": "n", "style": {"color": "red"}}
        self.assertEqual(WorkflowUpdate(canvas_nodes=[node]).canvas_nodes, [{"id": "n"}])

    def test_omitted_canvas_stays_none(self) -> None:
        self.assertIsNone(WorkflowUpdate(name="x").canvas_nodes)

    def test_node_without_id_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            WorkflowUpdate(canvas_nodes=[{"type": "step"}])


class RepairScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine, tables=[User.__table__, Workflow.__table__])
        self.addCleanup(engine.dispose)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(self.db.close)
        self.db.add_all(
            [
                Workflow(
                    id=1,
                    name="dirty",
                    canvas_nodes=[DIRTY_NODE],
                    canvas_edges=[DIRTY_EDGE],
                    ai_released=True,
                ),
                Workflow(
                    id=2, name="clean", canvas_nodes=[{"id": "a", "data": {}}], canvas_edges=[]
                ),
            ]
        )
        self.db.commit()

    def test_dry_run_reports_without_writing(self) -> None:
        self.assertEqual(strip_workflows(self.db, apply=False), [(1, "dirty", True)])
        self.assertIn("domAttributes", self.db.get(Workflow, 1).canvas_nodes[0])

    def test_apply_cleans_only_dirty_rows(self) -> None:
        before = datetime(2020, 1, 1, tzinfo=UTC)
        self.db.get(Workflow, 1).updated_at = before
        self.db.commit()
        self.assertEqual(strip_workflows(self.db, apply=True), [(1, "dirty", True)])
        self.db.expire_all()
        wf = self.db.get(Workflow, 1)
        self.assertNotIn("domAttributes", wf.canvas_nodes[0])
        self.assertEqual(wf.canvas_nodes[0]["style"], {"width": 800})
        self.assertNotIn("domAttributes", wf.canvas_edges[0])
        self.assertEqual(wf.updated_at.replace(tzinfo=UTC), before)
        self.assertEqual(strip_workflows(self.db, apply=True), [])


if __name__ == "__main__":
    unittest.main()

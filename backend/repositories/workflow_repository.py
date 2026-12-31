from __future__ import annotations

import uuid as uuid_mod
from typing import Any

from sqlalchemy import select

from core.models.workflows import Workflow
from repositories.saved_items import SavedItemRepository
from repositories.updates import apply_updates

_UPDATABLE_FIELDS = frozenset(
    {
        "name",
        "description",
        "folder",
        "visibility",
        "canvas_nodes",
        "canvas_edges",
        "canvas_groups",
        "static_attributes",
        "is_version_controlled",
        "notes",
        "ai_released",
        "ai_released_by_id",
        "ai_released_at",
        "ai_description",
        "ai_result_node_id",
        "ai_devices_input",
        "ai_credential_inputs",
        "ai_allow_free_ip",
        "ai_release_stamp",
    }
)


def _same_id(value: Any, template_id: int) -> bool:
    try:
        return int(value) == template_id
    except (TypeError, ValueError):
        return False


class WorkflowRepository(SavedItemRepository[Workflow]):
    model = Workflow

    def create(
        self,
        *,
        name: str,
        creator_id: int,
        description: str | None,
        folder: str | None,
        visibility: str,
        canvas_nodes: list[dict[str, Any]] | None,
        canvas_edges: list[dict[str, Any]] | None,
        canvas_groups: list[dict[str, Any]] | None = None,
        static_attributes: list[dict[str, Any]] | None = None,
        is_version_controlled: bool = False,
    ) -> Workflow:
        workflow = Workflow(
            uuid=str(uuid_mod.uuid4()),
            name=name,
            creator_id=creator_id,
            description=description,
            folder=folder or "/",
            visibility=visibility,
            canvas_nodes=canvas_nodes or [],
            canvas_edges=canvas_edges or [],
            canvas_groups=canvas_groups or [],
            static_attributes=static_attributes or [],
            is_version_controlled=is_version_controlled,
        )
        self.db.add(workflow)
        self.db.commit()
        self.db.refresh(workflow)
        return workflow

    def update(self, workflow: Workflow, fields: dict[str, Any]) -> Workflow:
        apply_updates(workflow, fields, _UPDATABLE_FIELDS)
        self.db.commit()
        self.db.refresh(workflow)
        return workflow

    def template_is_referenced(self, template_id: int) -> bool:
        """True when any workflow has a render-jinja-template node using ``template_id``.

        A Python-side scan of the stored canvases; the table is small."""
        for nodes in self.db.scalars(select(Workflow.canvas_nodes)):
            for node in nodes or []:
                data = node.get("data") if isinstance(node, dict) else None
                if not isinstance(data, dict) or data.get("kind") != "render-jinja-template":
                    continue
                config = data.get("pluginConfig") or {}
                if isinstance(config, dict) and _same_id(config.get("template_id"), template_id):
                    return True
        return False

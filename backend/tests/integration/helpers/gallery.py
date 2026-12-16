"""Turn a gallery workflow (``contributing-data/workflow-gallery``) into a runnable test workflow.

A gallery file names things that exist only on its author's system: credentials (``credentials``
maps each name in the file to the lab's), templates (created in the test database), a Nautobot
source, a saved inventory, a git repository, a Mattermost source (``mattermost`` is the tuple
``(source id, team, channel)``). ``instantiate`` rewrites those references to the lab fixtures
and nothing else, so what runs is the shipped graph, step for step.
Where the lab cannot serve a step, the caller drops it by kind (``drop_kinds``, with its edges) or
changes one setting by node id (``overrides``) and says so in the test, so no deviation is a
surprise.
"""

from __future__ import annotations

import copy
import json
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from core.models.workflows import Workflow
from services.templates.templates_service import TemplatesService
from services.workflow.workflow_gallery_service import GALLERY_DIR
from tests.integration.helpers.workflows import build_linear_workflow


def load(name: str) -> dict[str, Any]:
    path: Path = GALLERY_DIR / f"{name}.json"
    return json.loads(path.read_text())


def create_templates(db: Session, templates: list[dict[str, Any]], user_id: int) -> dict[int, int]:
    """Create the export's templates; returns ``{id in the file: id in this database}``."""
    created: dict[int, int] = {}
    service = TemplatesService(db)
    for item in templates:
        row = service.create_template(
            name=f"itest-{item['name']}-{uuid.uuid4().hex[:6]}",
            description=item.get("description"),
            notes=item.get("notes"),
            template_type=item["template_type"],
            category=item["category"],
            content=item["content"],
            variables=item.get("variables") or {},
            pre_run_commands=item.get("pre_run_commands"),
            pre_run_use_textfsm=bool(item.get("pre_run_use_textfsm")),
            nautobot_attributes=item.get("nautobot_attributes"),
            credential_id=None,
            created_by="itest",
            acting_user_id=user_id,
        )
        created[int(item["id"])] = int(row["id"])
    return created


def _rewrite_config(
    kind: str,
    config: dict[str, Any],
    *,
    credentials: dict[str, str],
    template_ids: dict[int, int],
    nautobot_source_id: str,
    git_repository_id: int | None,
    device_filter: dict[str, Any] | None,
    mattermost: tuple[str, str, str] | None,
) -> dict[str, Any]:
    out = copy.deepcopy(config)
    if out.get("template_id") in template_ids:
        out["template_id"] = template_ids[out["template_id"]]
    if "mattermost_source_id" in out and mattermost is not None:
        out["mattermost_source_id"], out["team_name"], out["channel_name"] = mattermost
    if out.get("credential_reference") in credentials:
        out["credential_reference"] = credentials[out["credential_reference"]]
    if "nautobot_source_id" in out:
        out["nautobot_source_id"] = nautobot_source_id
    if "git_repository_id" in out and git_repository_id is not None:
        out["git_repository_id"] = git_repository_id
    if kind == "get-nautobot-devices" and device_filter is not None:
        # A saved inventory is a row in the author's database; the lab uses the same filter inline.
        for key in ("inventory_id", "inventory_name"):
            out.pop(key, None)
        out["inventory_type"] = "filter"
        out["device_filter"] = device_filter
    return out


def instantiate(
    db: Session,
    *,
    creator_id: int,
    name: str,
    credentials: dict[str, str],
    nautobot_source_id: str = "itest",
    git_repository_id: int | None = None,
    device_filter: dict[str, Any] | None = None,
    mattermost: tuple[str, str, str] | None = None,
    overrides: dict[str, dict[str, Any]] | None = None,
    enable: frozenset[str] = frozenset(),
    drop_kinds: frozenset[str] = frozenset(),
) -> Workflow:
    data = load(name)
    template_ids = create_templates(db, data.get("templates") or [], creator_id)
    dropped = {n["id"] for n in data["canvas_nodes"] if n["data"]["kind"] in drop_kinds}

    nodes = []
    for raw in data["canvas_nodes"]:
        if raw["id"] in dropped:
            continue
        node = copy.deepcopy(raw)
        node["data"]["pluginConfig"] = _rewrite_config(
            node["data"]["kind"],
            node["data"].get("pluginConfig") or {},
            credentials=credentials,
            template_ids=template_ids,
            nautobot_source_id=nautobot_source_id,
            git_repository_id=git_repository_id,
            device_filter=device_filter,
            mattermost=mattermost,
        )
        # A deliberate deviation from the shipped graph, named by node id by the caller.
        node["data"]["pluginConfig"].update((overrides or {}).get(raw["id"], {}))
        if raw["id"] in enable:
            node["data"].pop("disabled", None)
        nodes.append(node)
    edges = [
        e
        for e in data["canvas_edges"]
        if e["source"] not in dropped and e["target"] not in dropped
    ]
    return build_linear_workflow(
        db,
        creator_id=creator_id,
        nodes=nodes,
        edges=edges,
        name=f"itest-{name}",
        static_attributes=data.get("static_attributes") or [],
    )

"""Turn a gallery workflow (``contributing-data/workflow-gallery``) into a runnable test workflow.

A gallery file names things that exist only on its author's system: a credential, a Nautobot
source, a saved inventory, a git repository, a Mattermost source (``mattermost`` is the tuple
``(source id, team, channel)``). ``instantiate`` rewrites those
references to the lab fixtures and nothing else, so what runs is the shipped graph, step for step.
Steps the lab cannot serve are dropped *by name* (``drop_kinds``) together with their edges; the
caller says so in the test, so a dropped step is never a surprise.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from core.models.workflows import Workflow
from services.workflow.workflow_gallery_service import GALLERY_DIR
from tests.integration.helpers.workflows import build_linear_workflow


def load(name: str) -> dict[str, Any]:
    path: Path = GALLERY_DIR / f"{name}.json"
    return json.loads(path.read_text())


def _rewrite_config(
    kind: str,
    config: dict[str, Any],
    *,
    credential: str,
    nautobot_source_id: str,
    git_repository_id: int | None,
    device_filter: dict[str, Any] | None,
    mattermost: tuple[str, str, str] | None,
) -> dict[str, Any]:
    out = copy.deepcopy(config)
    if "mattermost_source_id" in out and mattermost is not None:
        out["mattermost_source_id"], out["team_name"], out["channel_name"] = mattermost
    if "credential_reference" in out:
        out["credential_reference"] = credential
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
    credential: str,
    nautobot_source_id: str = "itest",
    git_repository_id: int | None = None,
    device_filter: dict[str, Any] | None = None,
    mattermost: tuple[str, str, str] | None = None,
    drop_kinds: frozenset[str] = frozenset(),
) -> Workflow:
    data = load(name)
    dropped = {n["id"] for n in data["canvas_nodes"] if n["data"]["kind"] in drop_kinds}

    nodes = []
    for raw in data["canvas_nodes"]:
        if raw["id"] in dropped:
            continue
        node = copy.deepcopy(raw)
        node["data"]["pluginConfig"] = _rewrite_config(
            node["data"]["kind"],
            node["data"].get("pluginConfig") or {},
            credential=credential,
            nautobot_source_id=nautobot_source_id,
            git_repository_id=git_repository_id,
            device_filter=device_filter,
            mattermost=mattermost,
        )
        nodes.append(node)
    edges = [
        e
        for e in data["canvas_edges"]
        if e["source"] not in dropped and e["target"] not in dropped
    ]
    return build_linear_workflow(
        db, creator_id=creator_id, nodes=nodes, edges=edges, name=f"itest-{name}"
    )

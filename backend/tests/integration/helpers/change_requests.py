"""A staged change request on the lab: stage workflow run, deploy workflow, branch cleanup."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from tests.integration.helpers import faults, gallery
from tests.integration.helpers.api import API, bearer, lab_user, token_of, wait_for_run
from tests.integration.helpers.git_scratch import (
    delete_remote_branch,
    push_files,
    scratch_repository,
)
from tests.integration.helpers.workflows import edge, node

TEMPLATE = {
    "id": 1,
    "name": "itest-change",
    "description": "one harmless line per device",
    "notes": "",
    "template_type": "jinja2",
    "category": "netmiko",
    "content": "snmp-server contact itest-change-{{ device.name }}\n",
}


@dataclass(frozen=True)
class StagedChangeRequest:
    change_request: dict[str, Any]
    headers: dict[str, str]
    admin_id: int
    deploy_workflow_id: int
    scratch: dict[str, Any]
    marker: str
    devices: tuple[faults.ListDevice, ...]

    @property
    def id(self) -> int:
        return self.change_request["id"]

    @property
    def branch(self) -> str:
        return self.change_request["branch"]

    def repository(self, branch: str | None = None) -> dict[str, Any]:
        return {**self.scratch["repository"], "branch": branch or self.scratch["branch"]}


def _create_workflow(client, headers, name, nodes, edges) -> int:
    response = client.post(
        f"{API}/workflows",
        headers=headers,
        json={"name": name, "visibility": "public", "canvas_nodes": nodes, "canvas_edges": edges},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _deploy_workflow(mattermost: tuple[str, str, str], marker: str):
    nodes = [
        node("from_cr", "from-change-request", {"load_configs": True}),
        node(
            "notify",
            "notify-mattermost",
            {
                "mattermost_source_id": mattermost[0],
                "team_name": mattermost[1],
                "channel_name": mattermost[2],
                "message": f"{marker} deployed {{device_count}} device(s)",
            },
        ),
    ]
    return nodes, [edge("from_cr", "notify")]


def _stage_workflow(devices, template_id: int, repo_id: int, deploy_id: int):
    nodes = [
        node("list", "get-from-list", faults.list_config(*devices)),
        node("render", "render-jinja-template", {"template_id": template_id}),
        node(
            "open",
            "open-change-request",
            {
                "git_repository_id": repo_id,
                "content_source": "rendered_template",
                "source_step_node_id": "render",
                "filename_template": "{device.name}.cfg",
                "deploy_workflow_id": deploy_id,
                "title_template": "itest change request {run.id}",
            },
        ),
    ]
    return nodes, [edge("list", "render"), edge("render", "open")]


@contextmanager
def staged_change_request(
    client,
    db: Session,
    git_repository: dict[str, Any],
    mattermost: tuple[str, str, str],
    devices: tuple[faults.ListDevice, ...],
    deploy_factory: Callable[[str], tuple[list, list]] | None = None,
) -> Iterator[StagedChangeRequest]:
    """Run the stage workflow; yield the change request it recorded (status ``staged``).

    ``deploy_factory(marker)`` returns the nodes and edges of the deploy workflow; the default
    reads the reviewed files back and posts to Mattermost (no device is configured).

    The scratch repository, both workflows' templates and the ``manus/cr-*`` branch the app
    pushed are removed afterwards.
    """
    marker = f"itest-{uuid.uuid4().hex[:8]}"
    with scratch_repository(db, git_repository) as scratch, lab_user("admin") as admin:
        headers = bearer(token_of(client, admin))
        branch = None
        try:
            template_id = gallery.create_templates(db, [TEMPLATE], admin.id)[1]
            d_nodes, d_edges = (
                deploy_factory(marker) if deploy_factory else _deploy_workflow(mattermost, marker)
            )
            deploy_id = _create_workflow(client, headers, "itest-cr-deploy", d_nodes, d_edges)
            s_nodes, s_edges = _stage_workflow(devices, template_id, scratch["id"], deploy_id)
            stage_id = _create_workflow(client, headers, "itest-cr-stage", s_nodes, s_edges)

            started = client.post(f"{API}/workflows/{stage_id}/runs", headers=headers, json={})
            assert started.status_code == 201, started.text
            run = wait_for_run(client, started.json()["id"], headers)
            assert run["status"] == "success", run
            items = client.get(f"{API}/change-requests", headers=headers).json()["items"]
            (change_request,) = [c for c in items if c["source_run_id"] == run["id"]]
            branch = change_request["branch"]
            yield StagedChangeRequest(
                change_request=change_request,
                headers=headers,
                admin_id=admin.id,
                deploy_workflow_id=deploy_id,
                scratch=scratch,
                marker=marker,
                devices=devices,
            )
        finally:
            if branch:
                delete_remote_branch({**scratch["repository"], "branch": scratch["branch"]}, branch)


def push_extra_commit(repo_dict: dict[str, Any], tmp_path: Path, filename: str) -> None:
    """Push one more commit to ``repo_dict``'s branch (what a reviewer's late edit would do)."""
    files = {filename: "# added after review\n"}
    push_files(repo_dict, tmp_path, files, "itest: added after review")

"""Every shipped gallery workflow stays valid against the current step registry.

No lab device is needed: the files are checked structurally and with the real
``WorkflowValidationService``. Tier-2 findings (a credential, inventory, git
repository or source that the *test* database does not hold) are expected and
are left out; they depend on the user's setup, not on the workflow file.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import core.database as db_mod
from repositories.plugin_repository import PluginRepository
from services.plugin_registry.plugin_registry_service import PluginRegistryService
from services.workflow.workflow_gallery_service import GALLERY_DIR
from services.workflow.workflow_validation_service import WorkflowValidationService

pytestmark = [pytest.mark.integration, pytest.mark.postgres]

REGISTRY_PATH = Path(__file__).resolve().parents[2] / "workflow_steps" / "registry.yaml"
GALLERY_FILES = sorted(GALLERY_DIR.glob("*.json"))
EXPORT_FORMAT = "auxilium-workflow-v1"


@pytest.fixture(scope="module")
def registry():
    service = PluginRegistryService(PluginRepository(REGISTRY_PATH))
    return {p.id: p for p in service.load_registry().plugins}, service


@pytest.fixture
def session(_bootstrap_db):
    s = db_mod.SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _load(path: Path) -> dict:
    return json.loads(path.read_text())


def test_gallery_is_not_empty() -> None:
    assert GALLERY_FILES, f"no gallery files found in {GALLERY_DIR}"


@pytest.mark.parametrize("path", GALLERY_FILES, ids=lambda p: p.stem)
def test_export_shape(path: Path) -> None:
    data = _load(path)

    assert data["export_format"] == EXPORT_FORMAT
    assert isinstance(data["name"], str) and data["name"].strip()
    assert isinstance(data["canvas_nodes"], list) and data["canvas_nodes"]
    assert isinstance(data["canvas_edges"], list)


@pytest.mark.parametrize("path", GALLERY_FILES, ids=lambda p: p.stem)
def test_graph_is_consistent(path: Path, registry) -> None:
    plugins, _ = registry
    data = _load(path)
    nodes = {n["id"]: n for n in data["canvas_nodes"]}

    assert len(nodes) == len(data["canvas_nodes"]), "duplicate node ids"

    for node in nodes.values():
        kind = node["data"]["kind"]
        assert kind in plugins, f"node {node['id']!r}: unknown step kind {kind!r}"

    for edge in data["canvas_edges"]:
        assert edge["source"] in nodes, f"edge {edge['id']!r}: unknown source"
        assert edge["target"] in nodes, f"edge {edge['id']!r}: unknown target"
        kind = nodes[edge["source"]]["data"]["kind"]
        handle = edge.get("sourceHandle")
        # A canvas decoration (funnel, note) is not executed and has no outcomes of its own.
        if handle is None or not plugins[kind].executable:
            continue
        declared = {o.name for o in plugins[kind].outcomes}
        # route-on-attribute names its handles in the step config, not in the registry.
        if kind == "route-on-attribute":
            continue
        assert handle in declared, (
            f"edge {edge['id']!r}: step {kind!r} has no outcome {handle!r} "
            f"(declared: {sorted(declared)})"
        )


@pytest.mark.parametrize("path", GALLERY_FILES, ids=lambda p: p.stem)
def test_no_structural_validation_errors(path: Path, registry, session, admin_user) -> None:
    _, plugin_service = registry
    data = _load(path)

    result = WorkflowValidationService(session, plugin_service).validate(
        data["canvas_nodes"], data["canvas_edges"], acting_user_id=admin_user.id
    )

    errors = [f for f in result.findings if f.severity == "error" and f.tier != 2]
    assert not errors, "\n".join(
        f"[tier {f.tier}] {f.node_id}: {f.code}: {f.message}" for f in errors
    )

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel


class WorkflowValidateRequest(BaseModel):
    """Optional body for POST /workflows/{id}/validate. When `canvas_nodes` is
    given, it is validated as-is instead of the workflow's last-saved state —
    lets the canvas Validate button check unsaved edits. `canvas_edges` should
    be given alongside it (Tier 3's capability-flow walk needs the graph
    shape); omitting it degrades Tier 3 to treating every node as edge-less."""

    canvas_nodes: list[dict[str, Any]] | None = None
    canvas_edges: list[dict[str, Any]] | None = None
    # The draft's run inputs. Omitted with a draft: whether a step's run parameter is declared
    # is not checked.
    static_attributes: list[dict[str, Any]] | None = None


class ValidationFinding(BaseModel):
    node_id: str | None
    tier: int
    severity: Literal["error", "warning"]
    code: str
    message: str


class WorkflowValidationResult(BaseModel):
    findings: list[ValidationFinding]
    has_errors: bool

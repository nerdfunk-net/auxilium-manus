from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from models.workflow_canvas import clean_canvas_edges, clean_canvas_nodes

WorkflowVisibility = Literal["public", "private"]
StaticAttributeType = Literal["string", "number", "boolean", "reference", "secret", "attributes"]
# Keys the answer of an ``attributes`` input may hold: the askable fields of a
# set-default-attributes step (the shape of its git YAML ``devices:`` block).
ATTRIBUTE_ANSWER_KEYS = frozenset(
    {
        "role",
        "status",
        "location",
        "platform",
        "secrets_group",
        "tenant",
        "rack",
        "software_version",
        "serial",
        "asset_tag",
        "face",
        "position",
        "interface_type",
        "tags",
        "device_type",
        "custom_fields",
    }
)
# Kinds a `type == "reference"` attribute may point at. Registry-driven — the
# authoritative resolver map lives in services/execution/reference_resolver.py.
ReferenceKind = Literal["inventory", "credential"]


class StaticAttributeDef(BaseModel):
    """One run-scoped trigger input supplied when a run is started — manually by
    the operator, or per-schedule by a WorkflowSchedule. Resolved values are
    persisted on WorkflowRun.run_inputs and seeded into every device's
    attribute_bags under the reserved "run_input" bag — see
    services/execution/run_input_validation.py and
    services/workflow_context/run_inputs.py.

    A ``type == "reference"`` attribute does not carry a literal value but a
    reference to another row: ``ref_kind == "inventory"`` stores an inventory
    id (int), ``ref_kind == "credential"`` stores a credential name (str). The
    reference is resolved at dispatch time, scoped to the triggering user — see
    services/execution/reference_resolver.py.

    A ``type == "attributes"`` attribute holds the answers to the "Ask at run" fields of one
    set-default-attributes step; it is named after that node and declared by the builder. It
    has no default: the step's saved values are the defaults.

    A ``type == "secret"`` attribute is sealed (Fernet envelope) the moment it is
    received and is only ever stored, replayed and dispatched as that envelope;
    API responses show it redacted. It cannot have a default (S3-03).
    """

    name: str = Field(..., min_length=1, max_length=100)
    type: StaticAttributeType
    ref_kind: ReferenceKind | None = None
    default: Any | None = None
    required: bool = False

    @model_validator(mode="after")
    def _check_ref_kind(self) -> StaticAttributeDef:
        if self.type == "reference" and self.ref_kind is None:
            raise ValueError("ref_kind is required when type is 'reference'")
        if self.type != "reference" and self.ref_kind is not None:
            raise ValueError("ref_kind is only valid when type is 'reference'")
        if self.type == "secret" and self.default is not None:
            raise ValueError("a secret input cannot have a default value")
        if self.type == "attributes" and self.default is not None:
            raise ValueError("an attributes input cannot have a default value")
        return self


class _CanvasAllowList(BaseModel):
    """Drops every canvas node/edge field the builder does not store (models/workflow_canvas.py)."""

    @field_validator("canvas_nodes", check_fields=False)
    @classmethod
    def _allow_listed_nodes(cls, value: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
        return None if value is None else clean_canvas_nodes(value)

    @field_validator("canvas_edges", check_fields=False)
    @classmethod
    def _allow_listed_edges(cls, value: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
        return None if value is None else clean_canvas_edges(value)


class WorkflowCreate(_CanvasAllowList):
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = Field(None, max_length=2000)
    folder: str | None = Field("/", max_length=500)
    visibility: WorkflowVisibility = "private"
    canvas_nodes: list[dict[str, Any]] = Field(default_factory=list)
    canvas_edges: list[dict[str, Any]] = Field(default_factory=list)
    canvas_groups: list[dict[str, Any]] = Field(default_factory=list)
    static_attributes: list[StaticAttributeDef] = Field(default_factory=list)
    is_version_controlled: bool = False


class WorkflowUpdate(_CanvasAllowList):
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    folder: str | None = None
    visibility: WorkflowVisibility | None = None
    canvas_nodes: list[dict[str, Any]] | None = None
    canvas_edges: list[dict[str, Any]] | None = None
    canvas_groups: list[dict[str, Any]] | None = None
    static_attributes: list[StaticAttributeDef] | None = None
    is_version_controlled: bool | None = None
    # Optimistic concurrency: the ``updated_at`` the client loaded. When set and the row has been
    # changed since (another tab, an AI session, an administrator) the save is a 409. Omitted by
    # clients that do not care (AI apply script, restore, API clients): they behave as before.
    expected_updated_at: datetime | None = None


class WorkflowSummary(BaseModel):
    id: int
    uuid: str | None
    name: str
    creator_id: int | None
    creator_username: str | None
    description: str | None
    folder: str | None
    visibility: str
    is_version_controlled: bool
    notes: str | None = None
    ai_released: bool = False
    ai_description: str | None = None
    ai_result_node_id: str | None = None
    ai_devices_input: str | None = None
    ai_credential_inputs: list[str] = Field(default_factory=list)
    ai_allow_free_ip: bool = False
    ai_released_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class WorkflowAiReleaseRequest(BaseModel):
    """Release a workflow for Ask the Net: the assistant description and the one result step."""

    model_config = ConfigDict(extra="forbid")

    description: str = Field(..., min_length=1, max_length=4000)

    @field_validator("description")
    @classmethod
    def _description_not_blank(cls, value: str) -> str:
        """The assistant reads this as the tool documentation: spaces alone are no description."""
        stripped = value.strip()
        if not stripped:
            raise ValueError("a description is required")
        return stripped

    result_node_id: str | None = Field(None, min_length=1, max_length=255)
    # Text run input a Get from User step reads; devices the assistant names are put into it.
    devices_input: str | None = Field(None, min_length=1, max_length=255)
    # Credential run inputs the confirming user fills in on the card (never the model).
    credential_inputs: list[str] = Field(default_factory=list, max_length=10)
    # May the assistant pass an IPv4 address that is not in the inventory (onboarding)?
    allow_free_ip: bool = False


class WorkflowGitSyncStatus(BaseModel):
    """Outcome of the best-effort Git sync performed as part of a save.

    Git is a backup/history layer, not a transactional partner for the DB
    save — this is always reported, never raised as an error response.
    """

    status: Literal["ok", "failed", "skipped"]
    commit_sha: str | None = None
    pushed: bool = False
    message: str | None = None


class WorkflowResponse(WorkflowSummary):
    canvas_nodes: list[dict[str, Any]] | None
    canvas_edges: list[dict[str, Any]] | None
    canvas_groups: list[dict[str, Any]] | None
    static_attributes: list[StaticAttributeDef] | None
    # False when the workflow is released but the pin broke (a workflow it starts changed). Only
    # the single-workflow read computes it; everywhere else it keeps the default.
    ai_release_current: bool = True
    git_sync: WorkflowGitSyncStatus | None = None


class WorkflowListResponse(BaseModel):
    workflows: list[WorkflowSummary]
    total: int


class WorkflowNameCheckResponse(BaseModel):
    available: bool
    message: str | None = None
    existing_id: int | None = None


class WorkflowGitCommitEntry(BaseModel):
    hash: str
    short_hash: str
    message: str
    author: dict[str, str]  # {"name": ...}; the history carries no e-mail address
    date: str
    change_type: str | None = None


class WorkflowGitHistoryResponse(BaseModel):
    commits: list[WorkflowGitCommitEntry]
    repository_name: str


class WorkflowGitDiffRequest(BaseModel):
    commit_a: str = Field(..., min_length=4)
    commit_b: str = Field(..., min_length=4)


class WorkflowGitDiffResponse(BaseModel):
    diff_lines: list[str]
    left_lines: list[dict[str, Any]]
    right_lines: list[dict[str, Any]]
    stats: dict[str, int]


class WorkflowGitRestoreRequest(BaseModel):
    commit_sha: str = Field(..., min_length=4)


MAX_NOTES_CHARS = 100_000


class WorkflowNotesUpdate(BaseModel):
    notes: str | None = Field(None, max_length=MAX_NOTES_CHARS)


class WorkflowNotesResponse(BaseModel):
    notes: str | None
    updated_at: datetime


class WorkflowGalleryItem(BaseModel):
    id: str
    name: str
    description: str | None = None


class WorkflowGalleryListResponse(BaseModel):
    items: list[WorkflowGalleryItem]

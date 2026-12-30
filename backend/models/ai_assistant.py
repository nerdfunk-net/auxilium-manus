from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

AiProvider = Literal["anthropic", "gemini", "openai_compat"]
AiStatusReason = Literal[
    "ok", "no_permission", "disabled", "not_configured", "operator_disabled", "provider_not_allowed"
]


# Upper bound a user may set for ``max_turn_tokens``.
MAX_TURN_TOKENS_LIMIT = 10_000_000
# Lowest cap a user may set (0 clears it). A cap below one tool round of a normal conversation
# would make every question that uses a tool fail after its first model call.
MIN_TURN_TOKENS_LIMIT = 20_000


class UserAiSettingsUpdate(BaseModel):
    """Partial update: omitted fields are left unchanged. ``api_key`` is write-only."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    provider: AiProvider | None = None
    model: str | None = Field(default=None, max_length=128)
    # Only meaningful for provider "openai_compat". An empty string clears it.
    base_url: str | None = Field(default=None, max_length=512)
    api_key: SecretStr | None = Field(default=None, min_length=1, max_length=512)
    clear_api_key: bool = False
    share_inventory_data: bool | None = None
    share_device_addresses: bool | None = None
    share_custom_fields: bool | None = None
    share_config_context: bool | None = None
    share_content_data: bool | None = None
    share_report_data: bool | None = None
    # Token cap for one question (input + output of all steps). 0 = back to the default.
    max_turn_tokens: int | None = Field(default=None, ge=0, le=MAX_TURN_TOKENS_LIMIT)

    @field_validator("max_turn_tokens")
    @classmethod
    def _turn_tokens_not_absurdly_low(cls, value: int | None) -> int | None:
        if value is not None and 0 < value < MIN_TURN_TOKENS_LIMIT:
            raise ValueError(
                f"max_turn_tokens must be 0 (default) or at least {MIN_TURN_TOKENS_LIMIT}"
            )
        return value

    @field_validator("model")
    @classmethod
    def _model_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        # Control characters would forge lines in the audit log; the name is also length-capped.
        stripped = "".join(ch for ch in value if ch.isprintable()).strip()
        if not stripped:
            raise ValueError("model must not be blank")
        return stripped[:100]


class AiModelOption(BaseModel):
    id: str
    label: str
    description: str


class UserAiSettingsResponse(BaseModel):
    """What the owner may read back. The key itself is never returned, only ``api_key_set``."""

    enabled: bool
    provider: AiProvider
    model: str
    base_url: str | None
    api_key_set: bool
    # Ready to use: a key (anthropic, gemini) or a base URL + model (openai_compat).
    configured: bool
    share_inventory_data: bool
    share_device_addresses: bool
    share_custom_fields: bool
    share_config_context: bool
    share_content_data: bool
    share_report_data: bool
    # The user's own cap; None = the default below applies.
    max_turn_tokens: int | None = None
    default_turn_tokens: int = 0
    available_providers: list[AiProvider]
    # Selectable models per provider; the UI shows a picker, not a free-text field.
    available_models: dict[str, list[AiModelOption]]
    # What the operator allows (AI_ASSISTANT_ENABLED / AI_ALLOWED_PROVIDERS / AI_ALLOWED_DATA);
    # the settings page greys out the rest. No secrets.
    operator_enabled: bool = True
    operator_providers: list[str] = Field(default_factory=list)
    operator_data: list[str] = Field(default_factory=list)


class AiStatusResponse(BaseModel):
    available: bool
    reason: AiStatusReason


class ChatMessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=20000)


class EditorVariableIn(BaseModel):
    """A variable row from the template editor. ``is_auto`` marks device/run-derived variables;
    their values are never sent to the model (doc/ai_integration/AI_ASSISTANT.md §9b)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    type: str = Field(default="custom", max_length=50)
    value: str = Field(default="", max_length=50000)
    is_auto: bool = False


class TemplateEditorContext(BaseModel):
    """Current (possibly unsaved) state of the template editor, sent with each chat turn."""

    model_config = ConfigDict(extra="forbid")

    surface: Literal["template_editor"]
    name: str = Field(default="", max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    template_type: Literal["jinja2", "text", "textfsm"] = "jinja2"
    # "report": rendered once per report snapshot into Markdown, not once per device.
    category: Literal["netmiko", "report"] = "netmiko"
    content: str = Field(default="", max_length=200000)
    variables: list[EditorVariableIn] = Field(default_factory=list, max_length=200)


MAX_CANVAS_JSON_CHARS = 3_000_000


class WorkflowCanvasContext(BaseModel):
    """Current (possibly unsaved) workflow builder canvas, in the persisted shape."""

    model_config = ConfigDict(extra="forbid")

    surface: Literal["workflow_editor"]
    # The saved workflow (None while unsaved); its wiki notes are read on the server.
    workflow_id: int | None = Field(default=None, ge=1)
    name: str = Field(default="", max_length=255)
    canvas_nodes: list[dict[str, Any]] = Field(default_factory=list, max_length=500)
    canvas_edges: list[dict[str, Any]] = Field(default_factory=list, max_length=1000)
    canvas_groups: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    static_attributes: list[dict[str, Any]] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _bounded_size(self) -> WorkflowCanvasContext:
        size = len(
            json.dumps(
                [self.canvas_nodes, self.canvas_edges, self.canvas_groups, self.static_attributes],
                default=str,
            )
        )
        if size > MAX_CANVAS_JSON_CHARS:
            raise ValueError("The canvas is too large to send to the assistant")
        return self


class RunViewerContext(BaseModel):
    """The workflow runs page: which run (if any) the user has open. Read-only surface."""

    model_config = ConfigDict(extra="forbid")

    surface: Literal["run_viewer"]
    run_id: int | None = Field(default=None, ge=1)


MAX_FILTER_JSON_CHARS = 100_000


class InventoryContext(BaseModel):
    """The inventory page: its Nautobot source and the filter currently in the builder.

    Read and propose only: the assistant never saves an inventory.
    """

    model_config = ConfigDict(extra="forbid")

    surface: Literal["inventory"]
    source_id: str = Field(min_length=1, max_length=64)
    # The builder's (possibly unsaved) condition tree, as the client holds it. Untrusted: the
    # server only renders it, bounded, and only to a model the user shares inventory data with.
    filter_tree: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _bounded_filter(self) -> InventoryContext:
        if self.filter_tree is not None and (
            len(json.dumps(self.filter_tree, default=str)) > MAX_FILTER_JSON_CHARS
        ):
            raise ValueError("The current filter is too large to send to the assistant")
        return self


class ReportsContext(BaseModel):
    """The reports page: which report source it is using. Read-only surface."""

    model_config = ConfigDict(extra="forbid")

    surface: Literal["reports"]
    source_id: str = Field(default="report_data", min_length=1, max_length=64)


class GeneralContext(BaseModel):
    """The Ask the Net page: free questions about the network, answered with read-only tools.

    No client state is sent: the server decides what the model may read.
    """

    model_config = ConfigDict(extra="forbid")

    surface: Literal["general"]


AssistantContext = Annotated[
    TemplateEditorContext
    | WorkflowCanvasContext
    | RunViewerContext
    | InventoryContext
    | ReportsContext
    | GeneralContext,
    Field(discriminator="surface"),
]


class ChatRequest(BaseModel):
    """Stateless chat turn: the client holds the history and re-sends it (v1)."""

    model_config = ConfigDict(extra="forbid")

    messages: list[ChatMessageIn] = Field(min_length=1, max_length=50)
    context: AssistantContext | None = None


# The device types the user may choose when the inventory names none Netmiko knows. Must equal
# ``services.ai_assistant.device_access.DEVICE_DRIVERS`` (pinned by a test).
DeviceDriver = Literal[
    "arista_eos",
    "cisco_asa",
    "cisco_ios",
    "cisco_nxos",
    "cisco_xe",
    "cisco_xr",
    "hp_comware",
    "juniper_junos",
]


class DeviceCommandConfirmRequest(BaseModel):
    """The user's click on a proposed device command: only the signed token and the credential.

    The device and the commands are in the token (signed when the model proposed them), never in
    the body, so a request cannot ask for anything the user was not shown.
    """

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=4096)
    credential_id: int = Field(ge=1)
    # The user's choice of device type when the inventory's platform is not recognised.
    network_driver: DeviceDriver | None = None


class WorkflowRunConfirmRequest(BaseModel):
    """The user's click on a proposed workflow run: only the signed token.

    The workflow, inputs and devices are in the token (signed when the model proposed them), never
    in the body, so a request cannot start anything the user was not shown.
    """

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=16384)
    # Credential run input name -> credential name, chosen by the user on the card. Only the inputs
    # the release declared are accepted, and each must be usable by the user (checked on start).
    credentials: dict[str, str] = Field(default_factory=dict, max_length=10)
    # The user's device type for addresses outside the inventory (a closed list).
    free_ip_driver: DeviceDriver | None = None


class WorkflowRunConfirmResponse(BaseModel):
    run_id: int
    workflow_id: int


class ReportGenerateRequest(BaseModel):
    """The user's click on a proposed report: only the signed token.

    The report (sections, queries, template) is in the token, signed when the model proposed it,
    never in the body, so a request cannot generate anything the user was not shown.
    """

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=65536)


class ReportGenerateResponse(BaseModel):
    snapshot_id: int
    name: str
    status: str
    sections_failed: int


class CommandParseError(BaseModel):
    """One command whose output could not be parsed; the text is fixed, never device output."""

    command: str
    error: str


class DeviceCommandResponse(BaseModel):
    success: bool
    error: str | None = None
    device_name: str
    commands: list[str]
    # Redacted, capped text. ``handle`` (when set) lets the assistant read it with fetch_slice.
    output: str
    truncated: bool
    handle: str | None = None
    # The parser the user saw on the card (signed in the token), the rows behind ``parsed_handle``
    # and the same data as indented JSON (cut) for the card; doc/AI_TOOL_CHAIN.md §43.
    parser: str = "none"
    parsed_handle: str | None = None
    parsed_text: str = ""
    parse_errors: list[CommandParseError] = Field(default_factory=list)


class ConfigTextResponse(BaseModel):
    """The redacted text of a backed-up config (for a download; the chat only shows a preview)."""

    device: str
    kind: str
    committed_at: str | None = None
    text: str


class ParsedRowsResponse(BaseModel):
    """The full rows behind a ``parsed_handle`` (for a download; the card text is cut)."""

    parser: str
    rows: list[dict[str, Any]]


class CompareResultResponse(BaseModel):
    """The two lists of a file comparison, for the card and its CSV download (§61).

    The values are never sent to the model: they are fetched here by the user's browser.
    """

    repository: str
    file: str
    key_column: str
    nautobot_field: str
    match_mode: str
    case_insensitive: bool
    filters: dict[str, Any]
    counts: dict[str, int]
    columns: list[str]
    partial: bool
    kept: dict[str, int] | None = None
    rows: list[dict[str, Any]]


class PortPanelResponse(BaseModel):
    """The front panel of a device, for the card (doc/AI_TOOL_CHAIN.md §67)."""

    device: str
    layout: dict[str, Any]
    layout_origin: str
    partial: bool
    ports: list[dict[str, str]]


class TopologyResponse(BaseModel):
    """A network diagram, for the card (doc/AI_TOOL_CHAIN.md §69)."""

    title: str
    source: str
    notes: list[str]


class AiProxySettingsUpdate(BaseModel):
    """Full replacement of the global AI proxy settings (admin only)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    url: str = Field(default="", max_length=512)
    # A global "Basic Auth" (generic) credential; omitted for a proxy without authentication.
    credential_id: int | None = Field(default=None, ge=1)
    # Hosts that skip the proxy: a name, a domain suffix (corp.example) or a CIDR (10.0.0.0/8).
    bypass_hosts: list[Annotated[str, Field(min_length=1, max_length=255)]] = Field(
        default_factory=list, max_length=50
    )

    @field_validator("url")
    @classmethod
    def _strip_url(cls, value: str) -> str:
        return value.strip()

    @field_validator("bypass_hosts")
    @classmethod
    def _clean_hosts(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for raw in values:
            entry = raw.strip().lower()
            if not entry or not all(ch.isalnum() or ch in "-._*:/" for ch in entry):
                raise ValueError("bypass_hosts entries may contain only letters, digits and -._*:/")
            if entry not in cleaned:
                cleaned.append(entry)
        return cleaned


class AiProxySettingsResponse(BaseModel):
    """The proxy password never leaves the credential store; only the credential reference does."""

    enabled: bool
    url: str
    credential_id: int | None
    credential_name: str | None
    bypass_hosts: list[str]
    # Ready to use: enabled with a URL.
    configured: bool

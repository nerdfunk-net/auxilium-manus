"""Pydantic models for Nautobot device source and saved inventories."""

from __future__ import annotations

from typing import Any, Literal, Self

from pydantic import BaseModel, Field, model_validator


class NautobotSourceRef(BaseModel):
    """Identifies a saved Nautobot source; the server looks up url/token."""

    source_id: str = Field(..., min_length=1, max_length=64)
    timeout: float = Field(default=30.0, ge=1, le=120)


class NautobotTestConnectionRequest(BaseModel):
    """Unsaved form values, or ``source_id`` to test stored credentials."""

    url: str | None = Field(default=None, min_length=1)
    credential_id: int | None = Field(default=None, gt=0)
    verify_ssl: bool = True
    timeout: float = Field(default=30.0, ge=1, le=120)
    source_id: str | None = Field(default=None, min_length=1, max_length=64)

    @model_validator(mode="after")
    def validate_source_or_credentials(self) -> Self:
        has_source = bool((self.source_id or "").strip())
        has_credentials = bool((self.url or "").strip()) and self.credential_id is not None
        if has_source == has_credentials:
            raise ValueError("Provide either source_id or both url and credential_id")
        return self


class NautobotTestConnectionResponse(BaseModel):
    success: bool
    message: str


class CreateInventoryRequest(BaseModel):
    name: str
    description: str | None = None
    conditions: list[dict[str, Any]] | None = None
    inventory_type: str = "filter"
    device_ids: list[str] | None = None
    template_category: str | None = None
    template_name: str | None = None
    scope: Literal["global", "private"] = "global"
    group_path: str | None = None


class UpdateInventoryRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    conditions: list[dict[str, Any]] | None = None
    inventory_type: str | None = None
    device_ids: list[str] | None = None
    template_category: str | None = None
    template_name: str | None = None
    scope: Literal["global", "private"] | None = None
    group_path: str | None = None


class InventoryResponse(BaseModel):
    id: int
    name: str
    description: str | None
    conditions: list[dict[str, Any]]
    inventory_type: str = "filter"
    device_ids: list[str] | None = None
    template_category: str | None
    template_name: str | None
    scope: str
    group_path: str | None = None
    created_by: str
    is_active: bool
    created_at: str | None = None
    updated_at: str | None = None


class ListInventoriesResponse(BaseModel):
    inventories: list[InventoryResponse]
    total: int


class NautobotConfiguredSource(BaseModel):
    """What a page needs to use a Nautobot source; never the token or its credential."""

    source_id: str
    url: str
    token_configured: bool


class NautobotConfiguredSourcesResponse(BaseModel):
    sources: list[NautobotConfiguredSource]


class GroupsResponse(BaseModel):
    groups: list[str]


class InventoryDeleteResponse(BaseModel):
    success: bool
    message: str


class ImportInventoryRequest(BaseModel):
    import_data: dict[str, Any]


LOCATION_OPERATORS_MESSAGE = (
    "The location field only supports the 'equals' and 'not_equals' operators; "
    "'contains' is not available for locations."
)
_CONTAINS_OPERATORS = frozenset({"contains", "not_contains"})

# Pseudo-field that selects every device. It is a building block for "all devices except ...":
# ``all_devices AND location not_equals X``. A condition needs a value everywhere, so its value is
# the fixed string "true"; any other value (empty, "false", ...) is rejected rather than treated as
# "every device".
ALL_DEVICES_FIELD = "all_devices"
ALL_DEVICES_VALUE = "true"
ALL_DEVICES_OPERATORS_MESSAGE = "The all_devices field only supports the 'equals' operator."
ALL_DEVICES_VALUE_MESSAGE = f"The all_devices field only accepts the value '{ALL_DEVICES_VALUE}'."
ALL_DEVICES_OR_MESSAGE = (
    "all_devices cannot be combined with other conditions under OR: every device OR anything "
    "is every device, so the other conditions would do nothing. Use AND to narrow it, or put "
    "what to leave out in a negated (NOT) group."
)


# A device's contact or team, stored as "contact:<name>" or "team:<name>". Nautobot filters the
# two through separate arguments, so the value has to say which one it names.
CONTACT_TEAM_FIELD = "contact_team"
CONTACT_TEAM_OPERATORS_MESSAGE = "The contact_team field only supports the 'equals' operator."
CONTACT_TEAM_VALUE_MESSAGE = "The contact_team field needs 'contact:<name>' or 'team:<name>'."


# A device's tenant, matched by name.
TENANT_FIELD = "tenant"
TENANT_OPERATORS_MESSAGE = "The tenant field only supports the 'equals' operator."


def split_contact_team_value(value: str) -> tuple[str, str]:
    """``(kind, name)`` of a contact_team value; ``ValueError`` for anything else."""
    kind, _, name = value.partition(":")
    kind = kind.lower()
    if kind not in ("contact", "team") or not name.strip():
        raise ValueError(CONTACT_TEAM_VALUE_MESSAGE)
    return kind, name


class LogicalCondition(BaseModel):
    field: str
    operator: str
    value: str

    @model_validator(mode="after")
    def _location_is_exact_match_only(self) -> Self:
        # Nautobot's GraphQL has no location name-contains filter, and a
        # "contains" match ("City" matching "City A") is not wanted for locations.
        if self.field == "location" and self.operator in _CONTAINS_OPERATORS:
            raise ValueError(LOCATION_OPERATORS_MESSAGE)
        if self.field == ALL_DEVICES_FIELD:
            if self.operator != "equals":
                raise ValueError(ALL_DEVICES_OPERATORS_MESSAGE)
            if self.value != ALL_DEVICES_VALUE:
                raise ValueError(ALL_DEVICES_VALUE_MESSAGE)
        if self.field == CONTACT_TEAM_FIELD:
            if self.operator != "equals":
                raise ValueError(CONTACT_TEAM_OPERATORS_MESSAGE)
            split_contact_team_value(self.value)
        if self.field == TENANT_FIELD and self.operator != "equals":
            raise ValueError(TENANT_OPERATORS_MESSAGE)
        return self


class LogicalOperation(BaseModel):
    operation_type: str
    conditions: list[LogicalCondition] = Field(default_factory=list)
    nested_operations: list[LogicalOperation] = Field(default_factory=list)

    @model_validator(mode="after")
    def _all_devices_is_not_ored(self) -> Self:
        """``all_devices`` OR anything is every device, which silently makes the other
        conditions dead (and a one-click AND -> OR toggle would put an excluded location back).
        Only a NOT nested operation may sit beside it: that one is subtracted, not ORed."""
        if self.operation_type.upper() != "OR":
            return self
        if not any(c.field == ALL_DEVICES_FIELD for c in self.conditions):
            return self
        others = len(self.conditions) > 1 or any(
            op.operation_type.upper() != "NOT" for op in self.nested_operations
        )
        if others:
            raise ValueError(ALL_DEVICES_OR_MESSAGE)
        return self


LogicalOperation.model_rebuild()


class InventoryPreviewRequest(NautobotSourceRef):
    operations: list[LogicalOperation] = Field(default_factory=list)


class DeviceIdsPreviewRequest(NautobotSourceRef):
    """Preview an explicit, static list of Nautobot device IDs (no logical expression)."""

    device_ids: list[str] = Field(default_factory=list)


class DeviceInfo(BaseModel):
    id: str
    name: str | None = None
    serial: str | None = None
    location: str | None = None
    role: str | None = None
    tags: list[str] = Field(default_factory=list)
    device_type: str | None = None
    manufacturer: str | None = None
    platform: str | None = None
    platform_network_driver: str | None = None
    primary_ip4: str | None = None
    status: str | None = None
    tenant: str | None = None
    custom_fields: dict[str, Any] = Field(default_factory=dict)


class InventoryPreviewResponse(BaseModel):
    devices: list[DeviceInfo]
    total_count: int
    operations_executed: int


class RenameGroupRequest(BaseModel):
    old_path: str
    new_name: str


class RenameGroupResponse(BaseModel):
    updated_count: int
    new_path: str


class DeviceSearchRequest(NautobotSourceRef):
    """Search Nautobot devices by (partial) name."""

    search: str = Field(..., min_length=1)
    limit: int = Field(default=20, ge=1, le=100)


class DeviceSummary(BaseModel):
    id: str
    name: str | None = None
    primary_ip4: str | None = None
    platform: str | None = None
    network_driver: str | None = None


class DeviceSearchResponse(BaseModel):
    devices: list[DeviceSummary]


class DeviceDetailsRequest(NautobotSourceRef):
    """Fetch full Nautobot device details by ID."""

    device_id: str = Field(..., min_length=1)


class DeviceAttributesRequest(NautobotSourceRef):
    """Fetch the Nautobot attribute bag for a device (template editor preview)."""

    device_id: str = Field(..., min_length=1)
    list_of_attributes: list[str] = Field(default_factory=list)


class NautobotJobSummary(BaseModel):
    id: str
    name: str
    module_name: str | None = None
    grouping: str | None = None
    enabled: bool = True
    description: str | None = None


class NautobotJobListResponse(BaseModel):
    jobs: list[NautobotJobSummary]


class NautobotLocationTypeSummary(BaseModel):
    id: str
    name: str
    display: str
    parent_name: str | None = None
    nestable: bool = False


class NautobotLocationTypeListResponse(BaseModel):
    location_types: list[NautobotLocationTypeSummary]


class NautobotStatusSummary(BaseModel):
    id: str
    name: str


class NautobotStatusListResponse(BaseModel):
    statuses: list[NautobotStatusSummary]


class NautobotNamedObject(BaseModel):
    id: str
    name: str


class NautobotContactListResponse(BaseModel):
    contacts: list[NautobotNamedObject]
    teams: list[NautobotNamedObject]


class NautobotContactRoleListResponse(BaseModel):
    roles: list[NautobotNamedObject]


class NautobotJobVariable(BaseModel):
    """Mirrors Nautobot's ``JobVariableSerializer`` (GET .../jobs/{id}/variables/)."""

    name: str
    type: str
    label: str | None = None
    help_text: str | None = None
    default: Any | None = None
    required: bool = False
    min_length: int | None = None
    max_length: int | None = None
    min_value: int | None = None
    max_value: int | None = None
    choices: Any | None = None
    model: str | None = None


class NautobotJobVariablesResponse(BaseModel):
    variables: list[NautobotJobVariable]


class NautobotObjectResolveRequest(NautobotSourceRef):
    """Resolve a human-readable name to its Nautobot UUID (design-time "test resolve")."""

    resource_type: Literal[
        "location", "role", "status", "platform", "device", "device_type", "namespace", "rack"
    ]
    value: str = Field(..., min_length=1)
    content_type: str | None = None


class NautobotObjectResolveResponse(BaseModel):
    resolved: bool
    id: str | None = None

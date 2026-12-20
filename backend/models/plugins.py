from __future__ import annotations

import re
from pathlib import PurePath
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# ``resource:action`` as seeded in ``services/auth/rbac_seed.py`` (resources may be dotted).
_PERMISSION_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*:[a-z][a-z0-9_]*$")


def _checked_permissions(permissions: list[str], *, field: str) -> list[str]:
    """Every item ``resource:action``, none repeated."""
    malformed = [item for item in permissions if not _PERMISSION_PATTERN.fullmatch(item)]
    if malformed:
        raise ValueError(f"{field} must be 'resource:action': {malformed}")
    if len(permissions) != len(set(permissions)):
        raise ValueError(f"{field} must not repeat a permission")
    return permissions


class PluginIOField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    data_type: str = Field(..., min_length=1)
    required: bool = False
    default: Any = None
    example: Any = None


class PluginStepOutcome(BaseModel):
    """Named exit path for capability-based workflow routing."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, pattern=r"^[a-z][a-z0-9_-]*$")


class PluginMetadata(BaseModel):
    """Step configuration form fields shown in the node config panel."""

    model_config = ConfigDict(extra="forbid")

    configuration_input: list[PluginIOField] = Field(default_factory=list)


class PluginCondition(BaseModel):
    """A test on one key of a step's configuration.

    Exactly one of ``equals`` (text, ignoring case and surrounding space), ``none_of`` (anything
    outside the list, a blank value included), ``is_true`` (the step's own boolean parsing) or
    ``is_set`` (not blank). ``default`` stands in for a missing or blank value and mirrors the
    step's ``get_config()`` default. See ``doc/plans/ENFORCE_RBAC.md``.
    """

    model_config = ConfigDict(extra="forbid")

    config_key: str = Field(..., min_length=1)
    equals: str | None = None
    none_of: list[str] | None = None
    is_true: bool | None = None
    is_set: bool | None = None
    default: Any = None

    @model_validator(mode="after")
    def validate_exactly_one_condition(self) -> PluginCondition:
        conditions = [self.equals, self.none_of, self.is_true, self.is_set]
        if sum(condition is not None for condition in conditions) != 1:
            raise ValueError("a rule needs exactly one of equals, none_of, is_true, is_set")
        if self.is_true is False or self.is_set is False:
            raise ValueError("is_true and is_set can only be true")
        return self


class PluginPermissionRule(PluginCondition):
    """Permissions a step needs only when its configuration says so (the condition above)."""

    require: list[str] = Field(..., min_length=1)

    @field_validator("require")
    @classmethod
    def validate_require(cls, permissions: list[str]) -> list[str]:
        return _checked_permissions(permissions, field="require")


class PluginGitWrite(BaseModel):
    """A step that commits and pushes to the configured branch of a git repository.

    ``repository_key`` is the configuration key holding the repository id; ``when`` limits it to the
    configurations that really write (``store-artifact`` only with a git destination). Such a step
    is held to the same rule as a direct edit in the Git Files editor: a repository of a sensitive
    category needs the admin role (``services/git/write_policy.py``).
    """

    model_config = ConfigDict(extra="forbid")

    repository_key: str = Field(..., min_length=1)
    when: PluginCondition | None = None


class PluginDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., pattern=r"^[a-z0-9][a-z0-9-]*$")
    name: str = Field(..., min_length=1)
    overview: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    artifact_type: str = Field(..., min_length=1)
    palette_category: str | None = None
    directory: str = Field(..., min_length=1)
    enabled: bool = True
    # False = canvas decoration only (no executor, skipped by StepRunner).
    executable: bool = True
    requires: list[str] = Field(default_factory=list)
    produces: list[str] = Field(default_factory=list)
    consumes: list[str] = Field(default_factory=list)
    requires_parsed: list[str] = Field(default_factory=list)
    produces_parsed: list[str] = Field(default_factory=list)
    outcomes: list[PluginStepOutcome] = Field(default_factory=list)
    metadata: PluginMetadata = Field(default_factory=PluginMetadata)
    primary_output: str | None = None
    # Permissions (``resource:action``, all required) the user a run acts for must hold for this
    # step, on top of ``workflows:execute`` (doc/plans/ENFORCE_RBAC.md). An empty list is a
    # decision: the step touches nothing outside the run.
    required_permissions: list[str] = Field(default_factory=list)
    # What the step needs only for some configurations (a git source, a push flag, a keyed crypto
    # algorithm, ...). Pure data, so the resolver evaluates it at save time without importing the
    # step: services/auth/step_permission_service.py.
    conditional_permissions: list[PluginPermissionRule] = Field(default_factory=list)
    # Set on the steps that push to a repository's configured branch (not on
    # ``open-change-request``, which pushes a per-change branch that is reviewed first).
    writes_git_repository: PluginGitWrite | None = None

    @field_validator("required_permissions")
    @classmethod
    def validate_required_permissions(cls, permissions: list[str]) -> list[str]:
        return _checked_permissions(permissions, field="required_permissions")

    @field_validator("directory")
    @classmethod
    def validate_directory(cls, directory: str) -> str:
        path = PurePath(directory)

        if path.is_absolute() or ".." in path.parts:
            raise ValueError("directory must be a relative path without parent traversal")

        return directory

    @model_validator(mode="after")
    def validate_unique_outcome_names(self) -> PluginDefinition:
        outcome_names = [outcome.name for outcome in self.outcomes]

        if len(outcome_names) != len(set(outcome_names)):
            raise ValueError("outcome names must be unique within a plugin")

        return self


class PluginRegistry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int = Field(..., ge=1)
    plugins: list[PluginDefinition] = Field(default_factory=list)


class PluginListResponse(BaseModel):
    plugins: list[PluginDefinition]


class PluginRegistryResponse(BaseModel):
    schema_version: int
    plugins: list[PluginDefinition]


class PluginConfigResponse(BaseModel):
    plugin_id: str
    config: dict[str, Any]

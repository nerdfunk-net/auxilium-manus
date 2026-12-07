"""Pydantic models for TTP shim sources and templates."""

from __future__ import annotations

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.source_keys import SOURCE_ID_PATTERN

_SOURCE_ID_REGEX = SOURCE_ID_PATTERN.pattern


class TtpSourceCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(..., pattern=_SOURCE_ID_REGEX, max_length=64)
    url: str = Field(..., min_length=1)
    credential_id: int = Field(..., gt=0)
    verify_ssl: bool = False
    timeout: float = Field(default=90.0, ge=1, le=300)


class TtpSourceUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str | None = Field(default=None, min_length=1)
    credential_id: int | None = Field(default=None, gt=0)
    verify_ssl: bool | None = None
    timeout: float | None = Field(default=None, ge=1, le=300)


class TtpTestConnectionRequest(BaseModel):
    """Unsaved form values, or ``source_id`` to test stored credentials."""

    model_config = ConfigDict(extra="forbid")

    url: str | None = Field(default=None, min_length=1)
    credential_id: int | None = Field(default=None, gt=0)
    verify_ssl: bool = False
    timeout: float = Field(default=30.0, ge=1, le=300)
    source_id: str | None = Field(default=None, min_length=1, max_length=64)

    @model_validator(mode="after")
    def validate_source_or_inline(self) -> Self:
        has_source = bool((self.source_id or "").strip())
        has_inline = bool((self.url or "").strip()) and self.credential_id is not None
        if has_source == has_inline:
            raise ValueError("Provide either source_id or both url and credential_id")
        return self


class TtpSourceResponse(BaseModel):
    source_id: str
    url: str
    verify_ssl: bool
    timeout: float
    credential_id: int | None = None
    credential_name: str | None = None


class TtpSourceListResponse(BaseModel):
    sources: list[TtpSourceResponse]
    total: int


class TtpTestConnectionResponse(BaseModel):
    success: bool
    message: str


class TtpTemplateListResponse(BaseModel):
    templates: list[str]
    # Why the list is empty (no repository, no ttp/ folder), for the step panel.
    problem: str | None = None

"""Request/response models for update-attribute editor APIs."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field


class RegexFlagsModel(BaseModel):
    case_insensitive: bool = False
    multiline: bool = False
    dotall: bool = False


class UpdateAttributeProbeRequest(BaseModel):
    sample_text: str = Field(max_length=1_000_000)
    pattern: str = Field(max_length=1_000)
    destination_template: str = Field(max_length=10_000)
    regex_flags: RegexFlagsModel = Field(default_factory=RegexFlagsModel)


class UpdateAttributeProbeDeviceRequest(BaseModel):
    device: dict[str, Any]
    source_path: str = Field(max_length=500)
    pattern: str = Field(max_length=1_000)
    destination_template: str = Field(max_length=10_000)
    regex_flags: RegexFlagsModel = Field(default_factory=RegexFlagsModel)


class UpdateAttributeProbeResponse(BaseModel):
    matched: bool
    source_text: str | None = None
    full_match: str | None = None
    groups: dict[str, str] = Field(default_factory=dict)
    named_groups: dict[str, str] = Field(default_factory=dict)
    destination_value: str | None = None


# The limits of services/workflow_context/attribute_date.py (MAX_TIMESTAMP_LENGTH,
# MAX_FORMAT_LENGTH, MAX_INPUT_FORMATS); test_update_attribute_timestamp_probe.py keeps them equal.
class UpdateAttributeTimestampProbeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sample_text: str = Field(max_length=64)
    output_format: str = Field(max_length=200)
    dayfirst: bool = True
    yearfirst: bool = False
    input_formats: list[Annotated[str, Field(max_length=200)]] = Field(
        default_factory=list, max_length=20
    )


class UpdateAttributeTimestampProbeResponse(BaseModel):
    parsed: bool
    source_text: str | None = None
    destination_value: str | None = None

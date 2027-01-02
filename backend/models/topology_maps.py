"""Saved topology map API models (doc/TOPOLOGY_MAP.md)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from models.topology_map import (
    MAX_DEVICES,
    MAX_LINKS_PER_DEVICE,
    MAX_MANUAL_LINKS,
    MAX_TOTAL_LINKS,
    ManualLink,
    NeighborLink,
)
from models.topology_map_functions import FunctionName

Visibility = Literal["public", "private"]
MapColor = Literal["default", "gray", "red", "orange", "yellow", "green", "blue", "purple"]
LabelDirection = Literal["level", "along"]
_MAX_STYLES = 1000
_MAX_PLACES = 500
_Note = Annotated[str, Field(max_length=2000)]
# Device names, as the keys of places and device colors.
_Name = Annotated[str, Field(max_length=255)]
# ``device`` or ``device|port`` (the frontend's ``endName``).
_EndName = Annotated[str, Field(max_length=356)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SavedDevice(_Strict):
    name: str = Field(min_length=1, max_length=255)
    origin: Literal["nautobot", "live"]
    driver: str = Field(default="", max_length=64)
    ip: str | None = Field(default=None, max_length=64)
    links: list[NeighborLink] = Field(default_factory=list, max_length=MAX_LINKS_PER_DEVICE)
    notes: list[_Note] = Field(default_factory=list, max_length=100)
    # Why the last read failed; such a device is saved without links.
    error: str | None = Field(default=None, max_length=2000)


class SavedManualLink(ManualLink):
    id: str = Field(min_length=1, max_length=64)


class Place(_Strict):
    x: float = Field(allow_inf_nan=False)
    y: float = Field(allow_inf_nan=False)


class SavedView(_Strict):
    hide_neighbors: bool = False
    direction: Literal["LR", "TD"] = "LR"


class LinkEnd(_Strict):
    device: str = Field(max_length=255)
    port: str = Field(default="", max_length=100)


class LinkRef(_Strict):
    ends: tuple[LinkEnd, LinkEnd]
    ordinal: int = Field(default=0, ge=0)


class LinkStyle(_Strict):
    labels: Literal["none", "one", "two"] | None = None
    line: Literal["solid", "dashed"] | None = None
    color: MapColor | None = None
    shape: Literal["straight", "bezier", "step", "smoothstep", "smart"] | None = None
    direction: LabelDirection | None = None
    end_directions: dict[_EndName, LabelDirection] | None = Field(default=None, max_length=8)


class SavedLinkStyle(_Strict):
    ref: LinkRef
    style: LinkStyle


class NodeStyle(_Strict):
    color: MapColor | None = None


class SavedLayout(_Strict):
    template: Literal["three-tier", "spine-leaf", "campus-edge", "ha-campus"]


_Coordinate = Annotated[float, Field(ge=-1_000_000, le=1_000_000, allow_inf_nan=False)]
_Length = Annotated[float, Field(ge=0, le=100_000, allow_inf_nan=False)]


class SavedAnnotation(_Strict):
    """A free label, line or frame."""

    id: str = Field(min_length=1, max_length=64)
    kind: Literal["label", "line", "box"]
    x: _Coordinate
    y: _Coordinate
    width: _Length = 0
    height: _Length = 0
    text: str = Field(default="", max_length=200)
    color: MapColor = "default"
    size: Literal["small", "medium", "large"] = "medium"
    line: Literal["solid", "dashed"] = "solid"
    # A slanted line that goes up from left to right across its box.
    rising: bool = False
    # Made by a layout template, which replaces it when applied again.
    templated: bool = False


class MapContent(_Strict):
    """What a map is made of. No credential, no selection, no device output."""

    source_id: str = Field(min_length=1, max_length=64)
    devices: list[SavedDevice] = Field(default_factory=list, max_length=MAX_DEVICES)
    manual_links: list[SavedManualLink] = Field(default_factory=list, max_length=MAX_MANUAL_LINKS)
    view: SavedView = Field(default_factory=SavedView)
    # The template the map was arranged with, if any.
    layout: SavedLayout | None = None
    annotations: list[SavedAnnotation] = Field(default_factory=list, max_length=200)
    positions: dict[_Name, Place] | None = Field(default=None, max_length=_MAX_PLACES)
    link_styles: list[SavedLinkStyle] = Field(default_factory=list, max_length=_MAX_STYLES)
    node_styles: dict[_Name, NodeStyle] = Field(default_factory=dict, max_length=_MAX_PLACES)

    # Functions set by hand, by device name; the other devices follow the rules.
    device_functions: dict[_Name, FunctionName] = Field(
        default_factory=dict, max_length=_MAX_PLACES
    )

    @field_validator("device_functions")
    @classmethod
    def _lower_case_names(cls, value: dict[str, str]) -> dict[str, str]:
        return {name.lower(): function for name, function in value.items()}

    @model_validator(mode="after")
    def _bounded(self) -> Self:
        if sum(len(device.links) for device in self.devices) > MAX_TOTAL_LINKS:
            raise ValueError(f"The map has too many links: at most {MAX_TOTAL_LINKS}")
        return self


class TopologyMapCreate(_Strict):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    folder: str | None = Field(default="/", max_length=500)
    visibility: Visibility = "private"
    content: MapContent


class TopologyMapUpdate(_Strict):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    folder: str | None = Field(default=None, max_length=500)
    visibility: Visibility | None = None
    content: MapContent | None = None
    # The ``updated_at`` the client loaded; a newer row makes the save a 409.
    expected_updated_at: datetime | None = None

    @model_validator(mode="after")
    def _no_null_required(self) -> Self:
        for field in ("name", "visibility", "content"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class TopologyMapSummary(BaseModel):
    id: int
    name: str
    creator_id: int | None
    creator_username: str | None
    description: str | None
    folder: str | None
    visibility: str
    created_at: datetime
    updated_at: datetime


class TopologyMapResponse(TopologyMapSummary):
    content: MapContent


class TopologyMapListResponse(BaseModel):
    maps: list[TopologyMapSummary]


class NameCheckResponse(BaseModel):
    available: bool
    message: str | None = None
    existing_id: int | None = None

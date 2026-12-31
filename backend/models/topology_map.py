"""Topology Map API models (doc/TOPOLOGY_MAP.md)."""

from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_DEVICES = 100
MAX_LINKS_PER_DEVICE = 500
MAX_MANUAL_LINKS = 200
# Over all devices of one drawing: the graph is built from every link sent, however few are drawn.
MAX_TOTAL_LINKS = 10_000
_NAME = 255
_PORT = 100

LinkOrigin = Literal["cable", "cdp", "lldp", "manual"]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NeighborLink(_Request):
    """What one device reported (or Nautobot documents) on one of its ports."""

    local_port: str = Field(default="", max_length=_PORT)
    neighbor: str = Field(min_length=1, max_length=_NAME)
    neighbor_port: str = Field(default="", max_length=_PORT)
    neighbor_ip: str | None = Field(default=None, max_length=64)
    via: Literal["cable", "cdp", "lldp"]
    # The neighbour is a device of the inventory, so it can be added to the map.
    in_inventory: bool = False
    # Why a live neighbour could not be matched (not looked up, more than one device, ...).
    inventory_note: str | None = Field(default=None, max_length=_NAME)


class NautobotNeighborsRequest(_Request):
    source_id: str = Field(min_length=1, max_length=64)
    device_name: str = Field(min_length=1, max_length=_NAME)


class LiveNeighborsRequest(NautobotNeighborsRequest):
    credential_id: int
    # The user's choice for a device whose platform the inventory does not map.
    network_driver: str | None = Field(default=None, max_length=64)


class NeighborsResponse(BaseModel):
    name: str
    ip: str | None
    links: list[NeighborLink]
    notes: list[str] = []


class MapDevice(_Request):
    name: str = Field(min_length=1, max_length=_NAME)
    ip: str | None = Field(default=None, max_length=64)
    links: list[NeighborLink] = Field(default_factory=list, max_length=MAX_LINKS_PER_DEVICE)


class ManualLink(_Request):
    a: str = Field(min_length=1, max_length=_NAME)
    a_port: str = Field(default="", max_length=_PORT)
    b: str = Field(min_length=1, max_length=_NAME)
    b_port: str = Field(default="", max_length=_PORT)

    @model_validator(mode="after")
    def _two_devices(self) -> Self:
        if self.a.casefold() == self.b.casefold():
            raise ValueError("A link needs two different devices")
        return self


class DiagramRequest(_Request):
    devices: list[MapDevice] = Field(max_length=MAX_DEVICES)
    manual_links: list[ManualLink] = Field(default_factory=list, max_length=MAX_MANUAL_LINKS)
    hide_neighbors: bool = False

    @model_validator(mode="after")
    def _bounded(self) -> Self:
        if sum(len(device.links) for device in self.devices) > MAX_TOTAL_LINKS:
            raise ValueError(f"The map has too many links: at most {MAX_TOTAL_LINKS}")
        return self


class DiagramNode(BaseModel):
    # Unique in one answer; the links name it.
    id: str
    name: str
    added: bool
    in_inventory: bool
    # The name to add it by; the drawn name may be a longer one the device reported.
    inventory_name: str | None = None
    inventory_note: str | None = None


class DiagramLink(BaseModel):
    a_id: str
    a: str
    a_port: str
    # The short form of the port, for the map ("Gi0/1").
    a_label: str
    b_id: str
    b: str
    b_port: str
    b_label: str
    via: list[LinkOrigin]


class DiagramResponse(BaseModel):
    nodes: list[DiagramNode]
    links: list[DiagramLink]
    omitted_nodes: int = 0
    omitted_links: int = 0

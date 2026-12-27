"""The front panel of a device: port states and their layout (doc/AI_TOOL_CHAIN.md §67).

Pure functions. The states come from the parsed rows of ``show interfaces``; the geometry comes
from a per-model YAML file in ``layouts/``. Any other device gets a generic 8, 16, 32 or 64 port
switch from ``layouts/generic/``. No port is ever dropped: what a model file does not place goes
on a generic switch below it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from functools import cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from services.network.interface_names import canonical_interface_name

LAYOUT_DIRECTORY = Path(__file__).parent / "layouts"
MAX_PORTS = 1000

UP, DOWN, DISABLED = "up", "down", "disabled"

# Canonical names of ports that exist on a front panel; logical interfaces (VLANs, loopbacks,
# bundles, sub-interfaces such as ``ge-0/0/0.0``) are left out.
_PHYSICAL = re.compile(
    # Cisco IOS / NX-OS / XR and Arista EOS
    r"(GigabitEthernet|FastEthernet|TenGigabitEthernet|TwentyFiveGigE|FortyGigabitEthernet"
    r"|FiftyGigE|HundredGigE|FourHundredGigE|TwoGigabitEthernet|FiveGigabitEthernet"
    r"|AppGigabitEthernet|Ethernet|mgmt|Management)\d[\d/]*"
    # IOS-XR management port
    r"|MgmtEth\d+(/\w+)+"
    # Junos: network ports (with a breakout channel) and management ports
    r"|(ge|xe|et|mge)-\d+/\d+/\d+(:\d+)?|(fxp|em|me)\d+",
    re.IGNORECASE,
)

GENERIC_DIRECTORY = LAYOUT_DIRECTORY / "generic"
_PADDING = 16
# Between a model's own panel and the generic one below it, and between stacked generic panels.
_PANEL_GAP = 32


class Block(BaseModel):
    """A group of sockets, filled column by column.

    A model file names its ports with ``prefix`` and ``first``. A generic file only has sockets:
    the server fills ``names``, and a socket without a name stays empty.
    """

    model_config = ConfigDict(extra="forbid")

    prefix: str = ""
    first: int = Field(default=1, ge=0)
    count: int = Field(ge=1, le=MAX_PORTS)
    rows: int = Field(ge=1, le=4)
    size: int = Field(ge=1)
    gap: int = Field(ge=0)
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    names: list[str] | None = None

    def port_names(self) -> list[str]:
        if self.names is not None:
            return self.names
        return [f"{self.prefix}{self.first + i}" for i in range(self.count)]

    def height(self) -> int:
        return min(self.rows, self.count) * (self.size + self.gap) - self.gap


class Layout(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str | None = None
    padding: int = Field(default=_PADDING, ge=0)
    blocks: list[Block]

    def bottom(self) -> int:
        return max(block.y + block.height() for block in self.blocks)

    def capacity(self) -> int:
        return sum(block.count for block in self.blocks)


def port_state(link_status: str, protocol_status: str) -> str:
    """``disabled`` (shut down), ``up`` (link and protocol up) or ``down``."""
    link, protocol = link_status.strip().lower(), protocol_status.strip().lower()
    # IOS, NX-OS and XR say "administratively down", EOS says "disabled".
    if "administratively" in link or link == "disabled":
        return DISABLED
    # Without a line protocol (NX-OS, Junos) the link alone decides.
    if link.startswith("up") and (not protocol or protocol.startswith("up")):
        return UP
    return DOWN


def _line_protocol(row: Mapping[str, Any]) -> str:
    """The line protocol of a row, or ``""`` when the platform's template has none."""
    protocol = str(row.get("protocol_status") or "").strip()
    if protocol:
        return protocol
    # The XR and NX-OS templates keep it in ``admin_state``. Junos uses that column for
    # "Enabled" / "Disabled", which says nothing about the protocol.
    admin = str(row.get("admin_state") or "").strip()
    return "" if admin.lower() in {"enabled", "disabled"} else admin


def _detail(row: Mapping[str, Any]) -> str:
    link = str(row.get("link_status") or "").strip()
    protocol = _line_protocol(row)
    return f"{link}, line protocol is {protocol}" if protocol else link


def ports_from_rows(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
    """One entry per physical port, keyed by its canonical name, in the order of the output.

    Every port is returned: the caller cuts at ``MAX_PORTS`` and says that it did.
    """
    ports: dict[str, dict[str, str]] = {}
    for row in rows:
        link = row.get("link_status")
        if not isinstance(link, str):
            continue
        name = canonical_interface_name(str(row.get("interface") or ""))
        if not _PHYSICAL.fullmatch(name):
            continue
        ports[name] = {
            "name": name,
            "state": port_state(link, _line_protocol(row)),
            "detail": _detail(row),
            "description": str(row.get("description") or ""),
            "speed": str(row.get("speed") or ""),
        }
    return list(ports.values())


def _read(path: Path) -> Layout:
    return Layout.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


@cache
def _model_layouts() -> dict[str, Layout]:
    layouts = [_read(path) for path in sorted(LAYOUT_DIRECTORY.glob("*.yaml"))]
    return {layout.model.casefold(): layout for layout in layouts if layout.model}


@cache
def _generic_layouts() -> tuple[Layout, ...]:
    """The generic switches, smallest first."""
    layouts = [_read(path) for path in GENERIC_DIRECTORY.glob("*.yaml")]
    return tuple(sorted(layouts, key=Layout.capacity))


def _port_order(name: str) -> tuple[str, list[int]]:
    """By interface type, then by the numbers, so 1/0/2 comes before 1/0/10."""
    return re.sub(r"[\d/]+$", "", name), [int(n) for n in re.findall(r"\d+", name)]


def _generic_blocks(names: Sequence[str], *, top: int) -> list[Block]:
    """``names`` on the smallest generic switch that holds them, more switches below if needed."""
    ordered = sorted(names, key=_port_order)
    templates = _generic_layouts()
    blocks: list[Block] = []
    offset = 0
    while ordered:
        template = next((t for t in templates if t.capacity() >= len(ordered)), templates[-1])
        for socket in template.blocks:
            taken, ordered = ordered[: socket.count], ordered[socket.count :]
            blocks.append(socket.model_copy(update={"y": socket.y + offset, "names": taken}))
        offset += template.bottom() + _PANEL_GAP - _PADDING
    if top > _PADDING:
        return [b.model_copy(update={"y": b.y + top - _PADDING}) for b in blocks]
    return blocks


def build_layout(model: str | None, names: Sequence[str]) -> tuple[Layout, str]:
    """The layout for ``names`` and where it came from: ``"model"`` or ``"generic"``."""
    known = _model_layouts().get((model or "").casefold())
    placed = {n for block in known.blocks for n in block.port_names()} if known else set()
    # A file for this model that places none of the device's ports does not describe it.
    if known is None or not placed.intersection(names):
        return Layout(model=model, blocks=_generic_blocks(names, top=_PADDING)), "generic"
    rest = [n for n in names if n not in placed]
    extra = _generic_blocks(rest, top=known.bottom() + _PANEL_GAP)
    return known.model_copy(update={"blocks": [*known.blocks, *extra]}), "model"

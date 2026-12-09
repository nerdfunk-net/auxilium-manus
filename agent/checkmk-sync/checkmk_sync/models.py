"""Data shapes shared by the normalizers (ported from cockpit ``models/nb2cmk.py``)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class DeviceExtensions:
    """A device in CheckMK terms. ``internal`` is never sent to CheckMK nor compared."""

    folder: str = ""
    attributes: dict[str, Any] = field(default_factory=dict)
    internal: dict[str, Any] = field(default_factory=dict)

    def model_dump(self) -> dict[str, Any]:
        return {"folder": self.folder, "attributes": self.attributes, "internal": self.internal}

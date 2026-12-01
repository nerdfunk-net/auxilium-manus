"""Input types shared by several tool modules (AT11 H8)."""

from __future__ import annotations

from typing import Annotated

from pydantic import StringConstraints

from services.ai_assistant.vocab import DEVICE_NAME_PATTERN, VRF_PATTERN

DeviceName = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=rf"^{DEVICE_NAME_PATTERN}$")
]
VrfName = Annotated[str, StringConstraints(strip_whitespace=True, pattern=rf"^{VRF_PATTERN}$")]
Ipv4 = Annotated[str, StringConstraints(strip_whitespace=True, max_length=15)]

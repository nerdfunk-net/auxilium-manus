"""Name patterns shared by the device-command catalogues and the tool inputs (AT11 H8).

The catalogues check a VRF before they substitute it into a command; the tool inputs refuse
the same names at the edge (``tools/inputs.py``). One pattern, so the two cannot drift.
"""

from __future__ import annotations

import re

# The device filters list_devices and compare_file_with_nautobot both take (inputs and reader).
DEVICE_FILTER_FIELDS = ("location", "role", "status", "tag", "device_type", "platform")

# An inventory device name as the device tools accept it.
DEVICE_NAME_PATTERN = r"[A-Za-z0-9._-]{1,100}"
# A VRF name the catalogues may put into a command.
MAX_VRF_CHARS = 32
VRF_PATTERN = rf"[A-Za-z0-9_.-]{{1,{MAX_VRF_CHARS}}}"
VRF_NAME = re.compile(VRF_PATTERN)

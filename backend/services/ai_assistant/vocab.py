"""Name patterns shared by the device-command catalogues and the tool inputs (AT11 H8).

The catalogues check a VRF before they substitute it into a command; the tool inputs refuse
the same names at the edge (``tools/inputs.py``). One pattern, so the two cannot drift.
"""

from __future__ import annotations

import re

# An inventory device name as the device tools accept it.
DEVICE_NAME_PATTERN = r"[A-Za-z0-9._-]{1,100}"
# A VRF name the catalogues may put into a command.
VRF_PATTERN = r"[A-Za-z0-9_.-]{1,32}"
VRF_NAME = re.compile(VRF_PATTERN)

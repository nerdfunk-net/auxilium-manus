"""The permissions a stored result was produced under (D2-a).

A handle lives for hours and the data classes it was read under are re-checked on every read, but
a role can lose the permission meanwhile. Each producer therefore records the permissions its read
needed (``resource:action``), and every read of the handle, by a tool or by a download route, asks
for them again. A result with none recorded needs none.
"""

from __future__ import annotations

# The Batfish query tools (``sources.batfish:query``).
BATFISH = frozenset({"sources.batfish:query"})
# A device output, what is parsed from it and what is built from the parse: the user ran it with
# ``netmiko:execute``.
DEVICE_OUTPUT = frozenset({"netmiko:execute"})
# A config backup read from a git repository.
CONFIG_BACKUP = frozenset({"git.files:read"})
# A search over selected devices also read the inventory.
CONFIG_DEVICE_SEARCH = frozenset({"git.files:read", "sources.nautobot:read"})
# A comparison of a repository file with Nautobot.
FILE_COMPARE = frozenset({"git.files:read", "sources.nautobot:read"})
# Links taken from a workflow run's step result.
RUN_RESULT = frozenset({"workflow_runs:read"})

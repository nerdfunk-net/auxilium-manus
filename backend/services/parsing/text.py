"""One cleaner for text a device sent (WP-8, H6; AT7-06, AT11-04).

The neighbour and BGP records of Ask the Net, the neighbour parser and the ``discover-network``
step all remove the same characters from device text before a model or a stored run sees it:
control, C1, zero-width, line and paragraph separators and bidirectional overrides. The class is
written with escapes on purpose (a literal override in source is what ruff ``PLE2502`` refuses).
The policy around the class (length, replacement, ellipsis) stays with the caller.
"""

from __future__ import annotations

import re
from typing import Any

DEFAULT_LIMIT = 100

#: Characters that never belong in text shown to a model or stored as data.
INVISIBLE = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\ufeff]")


def clean_device_text(
    value: Any, limit: int = DEFAULT_LIMIT, *, collapse: bool = True, mark_cut: bool = True
) -> str:
    """``value`` as plain, length-capped text; ``None`` gives ``""``.

    Invisible characters become spaces. ``collapse`` joins the words on single spaces (else the
    ends are only stripped); ``mark_cut`` appends "…" when the text was cut.
    """
    if value is None:
        return ""
    text = INVISIBLE.sub(" ", str(value))
    text = " ".join(text.split()) if collapse else text.strip()
    if len(text) <= limit:
        return text
    return f"{text[:limit]}…" if mark_cut else text[:limit]

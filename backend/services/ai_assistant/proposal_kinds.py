"""The ``kind`` values a tool may put in ``ToolOutput.proposal`` (G12, AT1-06, D8-d).

``proposal`` carries three different things; the ``kind`` says which, and the panel
(``frontend/.../ai-assistant/utils/proposal-parsers.ts``) reads exactly these kinds, pinned by
``tests/unit/test_ai_proposal_kinds.py``. The field is not renamed: a ``kind`` enum is the contract.

* **Signed-token proposals** are confirmed by the user's click, which calls a confirm endpoint with
  the token (device commands and everything built on them, workflow runs, report runs).
* **Editor proposals** are applied by the panel as unsaved state in the surface's editor; the user
  saves. Nothing runs on the server.
* **Display cards** only show something (a download button, a comparison, a diagram); they carry
  handles and counts, never data of the network. A ``diagram`` card carries the reviewed source of a
  playbook flowchart; a ``topology`` card carries a handle only.

A new kind is added here, in the frontend parser table and in the card switch together.
"""

from __future__ import annotations

TOKEN_KINDS = frozenset({"device_command", "workflow_run", "report_run"})
EDITOR_KINDS = frozenset(
    {
        "template",
        "workflow",
        "workflow_notes",
        "query",
        "report_outline",
        "section_text",
        "inventory",
    }
)
DISPLAY_KINDS = frozenset(
    {"config_download", "compare_result", "port_panel", "diagram", "topology"}
)

PROPOSAL_KINDS = TOKEN_KINDS | EDITOR_KINDS | DISPLAY_KINDS

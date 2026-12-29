"""``doc/ai_toolchain/PLAYBOOK_FLOWCHARTS.md`` follows the playbooks (doc/AI_TOOL_CHAIN.md §68)."""

from __future__ import annotations

import runpy
from pathlib import Path

GENERATOR = Path(__file__).resolve().parents[2] / "scripts" / "gen_playbook_flowcharts.py"


def test_the_flowchart_document_is_current() -> None:
    script = runpy.run_path(str(GENERATOR))

    assert script["DOCUMENT"].read_text(encoding="utf-8") == script["render_document"](), (
        "run python scripts/gen_playbook_flowcharts.py"
    )

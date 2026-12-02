#!/usr/bin/env python3
"""Write (or check) the generated tool catalogue in ``doc/ai_toolchain/REFERENCE.md``.

The catalogue is built from the code by ``services/ai_assistant/tool_catalogue.py`` and sits
between the two marker lines below. A hand edit inside the markers is overwritten; the guard
``tests/unit/test_ai_tool_catalogue.py`` fails when the block does not match the code.

    python scripts/gen_ai_tool_catalogue.py            # rewrite the block
    python scripts/gen_ai_tool_catalogue.py --check    # exit 1 when it is stale
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.ai_assistant.tool_catalogue import render_catalogue  # noqa: E402

REFERENCE = Path(__file__).resolve().parents[2] / "doc" / "ai_toolchain" / "REFERENCE.md"
BEGIN = "<!-- BEGIN GENERATED: tool-catalogue (scripts/gen_ai_tool_catalogue.py) -->"
END = "<!-- END GENERATED: tool-catalogue -->"


def split_document(text: str) -> tuple[str, str, str]:
    """The text before the block, the block's current body, and the text after it."""
    if text.count(BEGIN) != 1 or text.count(END) != 1:
        raise SystemExit(f"{REFERENCE} needs exactly one catalogue block ({BEGIN} ... {END})")
    head, rest = text.split(BEGIN, 1)
    body, tail = rest.split(END, 1)
    return head, body, tail


def render_document(text: str) -> str:
    head, _body, tail = split_document(text)
    return f"{head}{BEGIN}\n\n{render_catalogue()}\n{END}{tail}"


def main(argv: list[str]) -> int:
    text = REFERENCE.read_text(encoding="utf-8")
    new = render_document(text)
    if "--check" in argv:
        if new != text:
            print("The catalogue in REFERENCE.md is stale: run scripts/gen_ai_tool_catalogue.py")
            return 1
        return 0
    if new != text:
        REFERENCE.write_text(new, encoding="utf-8")
        print(f"updated {REFERENCE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

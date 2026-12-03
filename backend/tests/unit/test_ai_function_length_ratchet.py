"""Guard G8 (AT9b-10): long functions and large modules in services/ai_assistant only shrink.

The project rule is "functions under 50 lines, files under 800". A function counts as long
when it spans more than ``MAX_LINES`` lines from ``def`` to its last line (docstring
included, decorators not; methods and nested functions count). The legacy long functions are
pinned per file; the count may only fall. Splitting one is welcome; adding one, or growing a
short one past the limit, fails here. When a count falls, lower the entry (the stale check
names it); at zero, delete it. Same shape as ``test_step_function_length_ratchet.py``.
"""

from __future__ import annotations

import ast
import textwrap
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2] / "services" / "ai_assistant"
MAX_LINES = 50
MAX_MODULE_LINES = 800

LEGACY_LONG_FUNCTIONS: dict[str, int] = {
    "ai_assistant/agent_loop.py": 1,
    "ai_assistant/device_exec_service.py": 1,
    "ai_assistant/file_compare_reader.py": 1,
    "ai_assistant/interface_utilization.py": 1,
    "ai_assistant/neighbors/matching.py": 1,
    "ai_assistant/providers/anthropic_provider.py": 1,
    "ai_assistant/providers/gemini_provider.py": 1,
    "ai_assistant/providers/openai_compat_provider.py": 1,
    "ai_assistant/redaction.py": 1,
    "ai_assistant/surfaces.py": 2,
    "ai_assistant/tools/aci_policy_tools.py": 1,
    "ai_assistant/tools/bgp_learn_tools.py": 1,
    "ai_assistant/tools/catalyst_center_border_tools.py": 1,
    "ai_assistant/tools/catalyst_center_fabric_tools.py": 1,
    "ai_assistant/tools/catalyst_center_tools.py": 1,
    "ai_assistant/tools/catalyst_center_vn_tools.py": 1,
    "ai_assistant/tools/device_tools.py": 1,
    "ai_assistant/tools/glossary_tools.py": 1,
    "ai_assistant/tools/nautobot_tools.py": 1,
    "ai_assistant/tools/output_parse_tools.py": 1,
    "ai_assistant/tools/template_tools.py": 1,
}


def long_functions_in(source: str) -> list[str]:
    """Names of the functions (nested and methods included) longer than ``MAX_LINES``."""
    return [
        node.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node.end_lineno is not None
        and node.end_lineno - node.lineno + 1 > MAX_LINES
    ]


def _long_functions() -> Counter[str]:
    counts: Counter[str] = Counter()
    for path in sorted(ROOT.rglob("*.py")):
        if found := long_functions_in(path.read_text()):
            counts[path.relative_to(ROOT.parent).as_posix()] = len(found)
    return counts


def test_no_new_long_function() -> None:
    grown = {
        f: (LEGACY_LONG_FUNCTIONS.get(f, 0), n)
        for f, n in _long_functions().items()
        if n > LEGACY_LONG_FUNCTIONS.get(f, 0)
    }
    assert not grown, (
        f"function longer than {MAX_LINES} lines added or grown past the limit; split it "
        f"(allowed, found): {grown}"
    )


def test_ratchet_list_is_not_stale() -> None:
    actual = _long_functions()
    stale = {
        f: (n, actual.get(f, 0)) for f, n in LEGACY_LONG_FUNCTIONS.items() if actual.get(f, 0) < n
    }
    assert not stale, f"lower these entries (listed, found); delete at zero: {stale}"


def test_no_module_over_the_size_cap() -> None:
    big = {
        path.relative_to(ROOT.parent).as_posix(): lines
        for path in sorted(ROOT.rglob("*.py"))
        if (lines := len(path.read_text().splitlines())) > MAX_MODULE_LINES
    }
    assert not big, f"module longer than {MAX_MODULE_LINES} lines; split it: {big}"


def _function(name: str, lines: int, header: str = "def") -> str:
    """A function of exactly *lines* lines: the ``def`` line plus ``lines - 1`` statements."""
    return f"{header} {name}():\n" + "".join("    x = 1\n" for _ in range(lines - 1))


@pytest.mark.parametrize("header", ["def", "async def"])
def test_the_limit_is_fifty_lines_from_def_to_the_last_line(header: str) -> None:
    assert (MAX_LINES, MAX_MODULE_LINES) == (50, 800)  # the project rule, not a tuning knob
    assert long_functions_in(_function("f", MAX_LINES, header)) == []
    assert long_functions_in(_function("f", MAX_LINES + 1, header)) == ["f"]


def test_methods_and_nested_functions_count() -> None:
    inner = textwrap.indent(_function("m", MAX_LINES + 1), "    ")

    assert long_functions_in("class C:\n" + inner) == ["m"]
    assert long_functions_in("def outer():\n" + inner) == ["outer", "m"]

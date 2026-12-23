#!/usr/bin/env python3
"""
Guard G15: no dead symbol in ``services/ai_assistant``.

Vulture, run over the whole backend (not over ``tests``: a symbol only a test calls is dead in
production), reports every function, method, class and property nothing refers to. The two scopes
of a plain run each lie: the narrow scope (``services/ai_assistant`` alone) reports live symbols
whose callers are in ``routers`` or ``hatchet``, and the wide scope hides a dead symbol whose
*name* is used elsewhere. So the guard takes both:

1. **Wide scope** (the whole backend): every finding inside ``services/ai_assistant`` must be in
   ``REVIEWED_LIVE`` with a reason, and every entry there must still be a finding (two-sided).
2. **Name pass** for what the narrow scope reports and the wide scope hides: the name must have a
   real reference outside ``services/ai_assistant`` in production code (an import, an attribute,
   a call or a bare name, not its own ``def`` / ``class`` line). A symbol with none is dead behind
   a name collision.

Framework names vulture cannot see (``model_config``, the Jinja sandbox hook, validators) are
passed as ``--ignore-names`` / ``--ignore-decorators``. Pydantic input fields that are only
forwarded through ``**args.model_dump()`` are variables, which the name pass does not look at;
the wide scope lists the ones that remain in ``REVIEWED_LIVE``.

Exit status ``1`` on any violation. Usage (from ``backend/``)::

    python scripts/check_dead_symbols.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
SCOPE = "services/ai_assistant"
WIDE_ROOTS = (
    "services",
    "routers",
    "core",
    "models",
    "repositories",
    "hatchet",
    "workflow_steps",
    "scripts",
    "utils",
    "main.py",
    "start.py",
    "dependencies.py",
    "service_factory.py",
)
IGNORE_NAMES = "model_config,intercepted_binops"
IGNORE_DECORATORS = "@*validator*"

# (path under backend/, name) -> why it is live although no production code reaches it by name.
REVIEWED_LIVE: dict[tuple[str, str], str] = {
    (
        "services/ai_assistant/device_token.py",
        "_sign",
    ): "test seam: the tests forge a token with a wrong signature",
    (
        "services/ai_assistant/report_run_token.py",
        "_sign",
    ): "test seam: the tests forge a token with a wrong signature",
    (
        "services/ai_assistant/workflow_run_token.py",
        "_sign",
    ): "test seam: the tests forge a token with a wrong signature",
    (
        "services/ai_assistant/knowledge_loader.py",
        "clear_cache",
    ): "test seam: three test modules reset the playbook / knowledge cache with it",
    (
        "services/ai_assistant/neighbors/records.py",
        "routing_summary",
    ): "kept on purpose as the per-table API (tests pin it; FINDINGS 6.14, decided to stay)",
    (
        "services/ai_assistant/tools/nautobot_tools.py",
        "cabled_only",
    ): "input field forwarded to the reader by **args.model_dump()",
    (
        "services/ai_assistant/tools/nautobot_tools.py",
        "contact",
    ): "input field forwarded to the reader by **args.model_dump()",
    (
        "services/ai_assistant/tools/nautobot_tools.py",
        "team",
    ): "input field forwarded to the reader by **args.model_dump()",
    (
        "services/ai_assistant/tools/nautobot_tools.py",
        "dns_name_contains",
    ): "input field forwarded to the reader by **args.model_dump()",
}

_FINDING = re.compile(r"^(?P<path>[^:]+):(?P<line>\d+): unused (?P<kind>\w+) '(?P<name>[^']+)'")
_NAME_PASS_KINDS = frozenset({"function", "method", "class", "property"})
_EXTERNAL_ROOTS = tuple(r for r in WIDE_ROOTS if not r.endswith(".py"))


def parse_findings(output: str) -> list[tuple[str, int, str, str]]:
    """``(path, line, kind, name)`` of each vulture line."""
    found = []
    for line in output.splitlines():
        match = _FINDING.match(line)
        if match:
            found.append((match["path"], int(match["line"]), match["kind"], match["name"]))
    return found


def _vulture(roots: Iterable[str]) -> str:
    result = subprocess.run(  # noqa: S603 - fixed argument list, no shell
        [
            sys.executable,
            "-m",
            "vulture",
            *roots,
            "--min-confidence",
            "60",
            "--ignore-names",
            IGNORE_NAMES,
            "--ignore-decorators",
            IGNORE_DECORATORS,
        ],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=False,
    )
    # Vulture exits 3 when it found something, 1 or 2 when it could not run.
    if result.returncode not in (0, 3):
        raise SystemExit(f"vulture failed ({result.returncode}): {result.stderr.strip()}")
    return result.stdout


def has_external_reference(name: str, files: Iterable[tuple[str, str]]) -> bool:
    """Whether ``name`` is used in some ``(path, text)`` as more than its own definition."""
    word = re.compile(rf"\b{re.escape(name)}\b")
    definition = re.compile(rf"^\s*(async\s+def|def|class)\s+{re.escape(name)}\b")
    for _, text in files:
        for line in text.splitlines():
            code = line.split("#", 1)[0]
            if word.search(code) and not definition.match(code):
                return True
    return False


def _external_files() -> list[tuple[str, str]]:
    files = []
    for root in _EXTERNAL_ROOTS + tuple(r for r in WIDE_ROOTS if r.endswith(".py")):
        base = BACKEND / root
        paths = [base] if base.is_file() else sorted(base.rglob("*.py"))
        for path in paths:
            relative = path.relative_to(BACKEND).as_posix()
            if relative.startswith(SCOPE):
                continue
            files.append((relative, path.read_text(encoding="utf-8")))
    return files


def violations(wide: str, narrow: str, files: list[tuple[str, str]]) -> list[str]:
    problems: list[str] = []
    wide_in_scope = [f for f in parse_findings(wide) if f[0].startswith(SCOPE)]
    seen = {(path, name) for path, *_, name in wide_in_scope}
    for path, line, kind, name in wide_in_scope:
        if (path, name) not in REVIEWED_LIVE:
            problems.append(f"{path}:{line}: unused {kind} '{name}' (delete it or review it)")
    for path, name in sorted(set(REVIEWED_LIVE) - seen):
        problems.append(f"{path}: '{name}' is in REVIEWED_LIVE but vulture no longer reports it")
    for path, line, kind, name in parse_findings(narrow):
        if kind not in _NAME_PASS_KINDS or (path, name) in seen:
            continue
        if not has_external_reference(name, files):
            problems.append(
                f"{path}:{line}: unused {kind} '{name}' (hidden by a name collision: "
                "nothing outside services/ai_assistant refers to it)"
            )
    return problems


def main() -> int:
    wide = _vulture(WIDE_ROOTS)
    narrow = _vulture([SCOPE])
    problems = violations(wide, narrow, _external_files())
    for problem in problems:
        print(problem)
    if problems:
        print(f"\n{len(problems)} dead-symbol problem(s) in {SCOPE}")
        return 1
    print(f"No dead symbols in {SCOPE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

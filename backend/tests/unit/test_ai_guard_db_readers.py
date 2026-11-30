"""Guard G4: every ``Db*Reader`` class is instantiated by at least one unit test.

The assistant's readers hold the per-call permission checks (TOOL_ANATOMY §3). A reader no test
builds is a reader whose check no test runs: that is how the ACI permission could be deleted with
every test green (AT13-01). The check is syntactic: a call ``DbXReader(...)`` or
``module.DbXReader(...)`` in a test module counts; a mention in a string, a comment or a patch does
not.
"""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
PRODUCTION = ("services", "routers", "core")
TESTS = BACKEND / "tests"


def _reader_classes() -> dict[str, str]:
    found: dict[str, str] = {}
    for top in PRODUCTION:
        for path in (BACKEND / top).rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if "class Db" not in text:  # cheap filter; the parse below decides
                continue
            for node in ast.walk(ast.parse(text)):
                if (
                    isinstance(node, ast.ClassDef)
                    and node.name.startswith("Db")
                    and node.name.endswith("Reader")
                ):
                    found[node.name] = str(path.relative_to(BACKEND))
    return found


def _instantiated_in_tests(names: set[str]) -> set[str]:
    called: set[str] = set()
    for path in TESTS.rglob("test_*.py"):
        text = path.read_text(encoding="utf-8")
        if not any(name in text for name in names):  # cheap filter; the parse below decides
            continue
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Name):
                    called.add(func.id)
                elif isinstance(func, ast.Attribute):
                    called.add(func.attr)
    return called


def test_the_guard_finds_the_readers() -> None:
    readers = _reader_classes()

    assert {"DbAciReader", "DbBatfishReader", "DbGlossaryReader"} <= set(readers)


def test_every_db_reader_is_instantiated_by_a_test() -> None:
    readers = _reader_classes()
    untested = sorted(
        f"{name} ({where})"
        for name, where in readers.items()
        if name not in _instantiated_in_tests(set(readers))
    )

    assert untested == [], (
        "Each Db*Reader needs a test that builds it and runs its per-call checks "
        "(patch RBACService / SessionLocal / service_factory, not the reader): "
        + ", ".join(untested)
    )

"""Guard G4: every ``Db*Reader`` class is built **and used** by at least one unit test.

The assistant's readers hold the per-call permission checks (TOOL_ANATOMY §3). A reader no test
calls is a reader whose check no test runs: that is how the ACI permission could be deleted with
every test green (AT13-01). The check is syntactic. A reader counts as used by a test module when
the module

* calls a method on the new object: ``DbXReader(...).sources()``;
* binds the new object to a name or attribute and that name is the receiver of a call
  (``reader.sources()``) or an argument of a call (``build(reader)``, ``build(reader=reader)``); or
* passes the new object straight to a call: ``build(reader=DbXReader(...))``.

A module function that returns ``DbXReader(...)`` (a test's ``_reader(...)`` helper) is treated as
a constructor of that reader, so ``_reader().sources()`` counts like ``DbXReader(...).sources()``.

A bare ``reader = DbXReader(...)`` with nothing done to it does not count, nor does a mention in a
string, a comment or a patch. The guard cannot tell whether the call reached the permission check;
it only refuses a reader that no test does anything with.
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


def _called_name(node: ast.AST) -> str | None:
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    return func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)


def _factories(tree: ast.AST, names: set[str]) -> dict[str, str]:
    """Module functions that return a new reader: function name -> reader class."""
    found: dict[str, str] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for inner in ast.walk(node):
            if isinstance(inner, ast.Return) and _called_name(inner.value) in names:
                found[node.name] = _called_name(inner.value)  # type: ignore[assignment]
    return found


def _constructed(node: ast.AST | None, makers: dict[str, str]) -> str | None:
    """The reader ``node`` builds: ``DbX(...)``, ``module.DbX(...)`` or a factory; else None."""
    return makers.get(_called_name(node) or "") if node is not None else None


def _target_key(node: ast.AST) -> str | None:
    """A stable key for a binding target or a use: ``reader`` or ``self.reader``."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _target_key(node.value)
        return f"{base}.{node.attr}" if base else None
    return None


def _used_in_module(tree: ast.AST, names: set[str]) -> set[str]:
    makers = {name: name for name in names} | _factories(tree, names)
    used: set[str] = set()
    bound: dict[str, set[str]] = {}  # key -> reader classes bound to it
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign | ast.AnnAssign | ast.NamedExpr):
            reader = _constructed(node.value, makers)
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets if reader else ():
                key = _target_key(target)
                if key:
                    bound.setdefault(key, set()).add(reader)

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        receiver = node.func.value if isinstance(node.func, ast.Attribute) else None
        if receiver is not None:
            reader = _constructed(receiver, makers)
            if reader:
                used.add(reader)
            used |= bound.get(_target_key(receiver) or "", set())
        for arg in [*node.args, *(kw.value for kw in node.keywords)]:
            reader = _constructed(arg, makers)
            if reader:
                used.add(reader)
            used |= bound.get(_target_key(arg) or "", set())
    return used


def _used_in_tests(names: set[str]) -> set[str]:
    used: set[str] = set()
    for path in TESTS.rglob("test_*.py"):
        text = path.read_text(encoding="utf-8")
        if not any(name in text for name in names):  # cheap filter; the parse below decides
            continue
        used |= _used_in_module(ast.parse(text), names)
    return used


def test_the_guard_finds_the_readers() -> None:
    readers = _reader_classes()

    assert {"DbAciReader", "DbBatfishReader", "DbGlossaryReader"} <= set(readers)


def test_a_reader_that_is_only_constructed_does_not_count() -> None:
    names = {"DbNewReader"}

    snippets = (
        "reader = DbNewReader(1)",
        "x = m.DbNewReader(1)\n'DbNewReader(1).f()'",
        "def _r():\n    return DbNewReader(1)\nr = _r()",
    )

    for snippet in snippets:
        assert _used_in_module(ast.parse(snippet), names) == set(), snippet


def test_a_reader_that_is_called_or_handed_on_counts() -> None:
    names = {"DbNewReader"}
    snippets = (
        "DbNewReader(1).sources()",
        "reader = DbNewReader(1)\nreader.sources()",
        "self.reader = m.DbNewReader(1)\nawait self.reader.sources()",
        "reader = DbNewReader(1)\nbuild_toolbox(reader)",
        "build_toolbox(readers=DbNewReader(1))",
        "def _reader():\n    return DbNewReader(1)\n_reader().sources()",
        "def _reader():\n    return DbNewReader(1)\nr = _reader()\nr.sources()",
    )

    for snippet in snippets:
        assert _used_in_module(ast.parse(snippet), names) == names, snippet


def test_every_db_reader_is_used_by_a_test() -> None:
    readers = _reader_classes()
    used = _used_in_tests(set(readers))
    unused = sorted(f"{name} ({where})" for name, where in readers.items() if name not in used)

    assert unused == [], (
        "Each Db*Reader needs a test module that builds it and calls a method on it, or hands it "
        "to a call (a toolbox, a tool), so its per-call checks run; a bare constructor call does "
        "not count. Patch RBACService / SessionLocal / service_factory, not the reader: "
        + ", ".join(unused)
    )

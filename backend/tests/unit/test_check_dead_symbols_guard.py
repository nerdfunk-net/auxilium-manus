"""Guard G15 (scripts/check_dead_symbols.py): dead symbols in services/ai_assistant."""

from __future__ import annotations

import subprocess
import sys

import pytest

from scripts import check_dead_symbols as guard

AI = "services/ai_assistant"


@pytest.fixture(autouse=True)
def _no_reviewed_symbols(monkeypatch) -> None:
    """The real review list would show up as stale entries in a synthetic run."""
    monkeypatch.setattr(guard, "REVIEWED_LIVE", {})


def _line(path: str, name: str, kind: str = "function", line: int = 3) -> str:
    return f"{path}:{line}: unused {kind} '{name}' (60% confidence)"


def test_parse_findings_reads_path_line_kind_and_name() -> None:
    text = _line(f"{AI}/a.py", "gone", "method", 12) + "\nnot a finding\n"
    assert guard.parse_findings(text) == [(f"{AI}/a.py", 12, "method", "gone")]


def test_a_definition_line_is_not_a_reference() -> None:
    files = [("x.py", "def gone():\n    pass\nclass gone2: ...\n# gone()\n")]
    assert guard.has_external_reference("gone", files) is False
    assert guard.has_external_reference("gone2", files) is False


@pytest.mark.parametrize(
    "text",
    ["from m import gone", "obj.gone()", "x = gone", "async_def = 1; gone  # note"],
)
def test_an_import_attribute_call_or_name_is_a_reference(text: str) -> None:
    assert guard.has_external_reference("gone", [("x.py", text + "\n")]) is True


def test_a_longer_name_is_not_a_reference() -> None:
    assert guard.has_external_reference("gone", [("x.py", "gone_for_good()\n")]) is False


def test_a_wide_finding_that_is_not_reviewed_is_reported() -> None:
    problems = guard.violations(_line(f"{AI}/a.py", "gone"), "", [])
    assert len(problems) == 1 and "'gone'" in problems[0]


def test_a_wide_finding_outside_the_scope_is_ignored() -> None:
    assert guard.violations(_line("services/other/a.py", "gone"), "", []) == []


def test_a_reviewed_symbol_that_is_no_longer_reported_is_stale(monkeypatch) -> None:
    monkeypatch.setattr(guard, "REVIEWED_LIVE", {(f"{AI}/a.py", "old"): "reason"})
    (problem,) = guard.violations("", "", [])
    assert "no longer reports" in problem and "'old'" in problem


def test_a_reviewed_symbol_that_is_still_reported_passes(monkeypatch) -> None:
    monkeypatch.setattr(guard, "REVIEWED_LIVE", {(f"{AI}/a.py", "old"): "reason"})
    assert guard.violations(_line(f"{AI}/a.py", "old"), "", []) == []


def test_a_name_hidden_by_a_collision_is_reported() -> None:
    narrow = _line(f"{AI}/a.py", "hidden", "method")
    # The wide run did not report it; nothing outside the scope refers to it by name.
    (problem,) = guard.violations("", narrow, [("routers/r.py", "def hidden(): ...\n")])
    assert "'hidden'" in problem and "name collision" in problem


def test_a_narrow_finding_with_an_outside_user_passes() -> None:
    narrow = _line(f"{AI}/a.py", "used", "function")
    assert guard.violations("", narrow, [("routers/r.py", "from m import used\n")]) == []


def test_the_name_pass_leaves_variables_to_the_wide_scope() -> None:
    narrow = _line(f"{AI}/a.py", "field", "variable")
    assert guard.violations("", narrow, []) == []


def test_a_name_the_wide_scope_already_reported_is_not_reported_twice(monkeypatch) -> None:
    monkeypatch.setattr(guard, "REVIEWED_LIVE", {(f"{AI}/a.py", "kept"): "reason"})
    both = _line(f"{AI}/a.py", "kept")
    assert guard.violations(both, both, []) == []


def test_the_repository_has_no_dead_symbol(monkeypatch) -> None:
    result = subprocess.run(
        [sys.executable, str(guard.BACKEND / "scripts" / "check_dead_symbols.py")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout


def test_the_outside_files_are_production_code_outside_the_scope() -> None:
    paths = {path for path, _text in guard._external_files()}
    assert paths
    assert not any(path.startswith(AI) for path in paths)
    assert not any(path.startswith("tests/") for path in paths)
    assert "main.py" in paths
    assert any(path.startswith("routers/") for path in paths)

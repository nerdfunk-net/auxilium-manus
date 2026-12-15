"""regex_search_service against real throwaway repositories (the regex child is faked)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from _git_repo_builder import git, make_working_repo
from git import GitCommandError

from core.domain_exceptions import ServiceBusyError, UpstreamTimeoutError, ValidationFailedError
from core.regex_isolated import RegexOutcome
from services.git import regex_search_service as svc


@pytest.fixture
def work(tmp_path: Path) -> Path:
    repo = make_working_repo(tmp_path)
    (repo / "config" / "router1.cfg").write_text("hostname r1\nntp server 192.168.178.1\n")
    (repo / "config" / "other.txt").write_text("ntp server 192.168.178.1\n")
    git("add", "-A", cwd=repo)
    git("commit", "-m", "add ntp", cwd=repo)
    return repo


def fake_run(request: dict[str, Any]) -> RegexOutcome:
    """Same contract as the worker's search_lines, in process (tests only)."""
    flags = re.IGNORECASE if request["flags"]["case_insensitive"] else 0
    try:
        compiled = re.compile(request["pattern"], flags)
    except re.error as exc:
        return RegexOutcome(ok=False, error=f"invalid regular expression: {exc}")
    rows = []
    for item in request["items"]:
        lines = [
            [n, line]
            for n, line in enumerate(item["text"].splitlines(), start=1)
            if compiled.search(line)
        ][: request["max_lines"]]
        rows.append({"id": item["id"], "lines": lines})
    return RegexOutcome(ok=True, result=rows)


def current(work: Path, pattern: str, **kw: Any) -> svc.ScanResult:
    collected = svc.collect_current(
        work, directory=kw.get("directory", ""), file_filter=kw.get("file_filter", "")
    )
    return svc.scan_texts(collected, pattern, ignore_case=False, run=fake_run)


def history(work: Path, pattern: str, **kw: Any) -> svc.ScanResult:
    return svc.search_history(
        work,
        svc.history_head(work),
        pattern,
        directory=kw.get("directory", ""),
        file_filter=kw.get("file_filter", ""),
        ignore_case=kw.get("ignore_case", False),
    )


def kill_git_log(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make ``git log`` fail the way GitPython reports a ``kill_after_timeout`` kill (no race)."""
    from git.cmd import Git

    real = Git.execute

    def execute(self, command, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
        if "log" in command:
            raise GitCommandError(
                command, -9, stderr='Timeout: the command "git log" did not complete in 20 secs.'
            )
        return real(self, command, *args, **kwargs)

    monkeypatch.setattr(Git, "execute", execute)


# --- current files ------------------------------------------------------------------------------


def test_current_matches_regex_with_line_numbers(work: Path) -> None:
    result = current(work, r".*ntp server 192\.168\.178\.1.*")
    assert {(h["path"], h["line_number"]) for h in result.hits} == {
        ("config/router1.cfg", 2),
        ("config/other.txt", 1),
    }
    assert all(h["commit"] is None for h in result.hits)


def test_file_filter_is_a_case_insensitive_glob_and_folder_a_prefix(work: Path) -> None:
    assert [h["path"] for h in current(work, "ntp", file_filter="*.CFG").hits] == [
        "config/router1.cfg"
    ]
    assert current(work, "ntp", directory="nope").hits == []
    # A backslash separator (a pasted Windows path) means the same folder.
    assert len(current(work, "ntp", directory="config\\").hits) == 2


def test_skipped_files_are_reported_and_not_counted_as_searched(work: Path) -> None:
    collected = svc.collect_current(work, directory="", file_filter="")
    assert all(path != "data.bin" for path, _text in collected.files)
    assert collected.skipped >= 1  # data.bin


def test_a_file_over_the_size_cap_is_skipped_not_half_searched(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(svc, "MAX_FILE_BYTES", 10)
    collected = svc.collect_current(work, directory="", file_filter="*.cfg")
    assert collected.files == [] and collected.skipped == 1


def test_directory_escape_is_rejected(work: Path) -> None:
    with pytest.raises(ValidationFailedError):
        svc.collect_current(work, directory="../x", file_filter="")


def test_invalid_pattern_is_rejected_even_with_nothing_to_scan(work: Path) -> None:
    empty = svc.collect_current(work, directory="nope", file_filter="")
    assert empty.files == []
    with pytest.raises(ValidationFailedError):
        svc.scan_texts(empty, "(", ignore_case=False, run=fake_run)
    assert svc.scan_texts(empty, "ok", ignore_case=False, run=fake_run).hits == []


def test_a_busy_runner_is_a_retryable_error_not_stopped_files(work: Path) -> None:
    collected = svc.collect_current(work, directory="", file_filter="*.cfg")
    busy = RegexOutcome(ok=False, error="busy", busy=True)
    with pytest.raises(ServiceBusyError):
        svc.scan_texts(collected, "x", ignore_case=False, run=lambda _r: busy)


def test_a_killed_child_ends_the_scan_as_truncated(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(svc, "CHUNK_FILES", 1)
    collected = svc.collect_current(work, directory="", file_filter="")
    assert len(collected.files) > 1
    calls: list[int] = []

    def killed(request: dict[str, Any]) -> RegexOutcome:
        calls.append(len(request["items"]))
        return RegexOutcome(ok=False, error="The regular expression was stopped")

    result = svc.scan_texts(collected, "x", ignore_case=False, run=killed)
    assert calls == [1]  # no further chunk after the kill
    assert result.truncated and result.stopped_files == 1 and result.hits == []


def test_one_stopped_file_does_not_blame_the_rest(work: Path) -> None:
    collected = svc.collect_current(work, directory="", file_filter="")

    def one_stopped(request: dict[str, Any]) -> RegexOutcome:
        rows = fake_run(request).result
        rows[0] = {"id": rows[0]["id"], "lines": [], "stopped": True}
        return RegexOutcome(ok=True, result=rows)

    result = svc.scan_texts(collected, "ntp", ignore_case=False, run=one_stopped)
    assert result.stopped_files == 1 and result.hits and not result.truncated


def test_hits_are_capped(work: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(svc, "MAX_HITS", 1)
    result = current(work, "ntp")
    assert len(result.hits) == 1 and result.truncated


def test_clean_pattern_rules() -> None:
    with pytest.raises(ValidationFailedError):
        svc.clean_pattern("  ")
    with pytest.raises(ValidationFailedError):
        svc.clean_pattern("a\nb")
    assert svc.clean_pattern("a.*b") == "a.*b"


# --- history -----------------------------------------------------------------------------------


def test_history_finds_added_and_removed_lines(work: Path) -> None:
    (work / "config" / "other.txt").unlink()
    git("add", "-A", cwd=work)
    git("commit", "-m", "drop other", cwd=work)
    result = history(work, r"ntp server")
    by_path: dict[str, list[dict[str, Any]]] = {}
    for hit in result.hits:
        by_path.setdefault(hit["path"], []).append(hit["commit"])
    added = next(c for c in by_path["config/other.txt"] if c["change"] == "A")
    removed = next(c for c in by_path["config/other.txt"] if c["change"] == "D")
    assert added["view_ref"] == added["hash"]
    assert removed["view_ref"] == removed["parent"]  # a deleted file is opened one commit earlier
    assert removed["message"] == "drop other"


@pytest.mark.parametrize("quotepath", ["true", "false"])
def test_history_returns_raw_paths_whatever_quotepath_says(work: Path, quotepath: str) -> None:
    git("config", "core.quotepath", quotepath, cwd=work)
    (work / "config" / "café.cfg").write_text("ntp server 10.0.0.9\n")
    (work / "config" / 'a"b.cfg').write_text("ntp server 10.0.0.9\n")
    git("add", "-A", cwd=work)
    git("commit", "-m", "odd names", cwd=work)
    paths = {h["path"] for h in history(work, "10.0.0.9", file_filter="*.cfg").hits}
    assert paths == {"config/café.cfg", 'config/a"b.cfg'}


def test_history_filters_folder_case_and_bad_regex(work: Path) -> None:
    assert {h["path"] for h in history(work, "ntp", file_filter="*.cfg").hits} == {
        "config/router1.cfg"
    }
    assert history(work, "NTP", ignore_case=True).hits
    assert history(work, "NTP").hits == []
    assert {h["path"] for h in history(work, "hello", directory="config").hits} == set()
    assert history(work, "ntp", directory="README.md").hits == []  # a folder, not a file
    with pytest.raises(ValidationFailedError):
        history(work, "(")


def test_history_timeout_is_not_reported_as_a_bad_pattern(
    work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kill_git_log(monkeypatch)
    with pytest.raises(UpstreamTimeoutError):
        history(work, "ntp")


def test_another_git_failure_is_not_reported_as_a_bad_pattern(work: Path) -> None:
    with pytest.raises(GitCommandError):
        svc.search_history(work, "0" * 40, "ntp", directory="", file_filter="", ignore_case=False)


def test_history_option_like_pattern_is_not_an_option(work: Path) -> None:
    assert history(work, "--output=/tmp/x").hits == []


def test_history_head_names_the_checked_out_commit(work: Path) -> None:
    sha = git("rev-parse", "HEAD", cwd=work).stdout.strip()
    assert svc.history_head(work) == sha

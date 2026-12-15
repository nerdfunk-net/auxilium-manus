"""Regular-expression search in the files of a Git Files repository (current tree and history).

Two phases so the repository lease is not held while the slow part runs:

1. ``collect_current`` reads the texts from the local checkout, or ``history_head`` names the commit
   to search (both under the lease, in ``git_checkout``);
2. ``scan_texts`` hands the texts to ``core.regex_isolated`` (a killable child; the only place a
   user-supplied Python regex ever runs), or ``search_history`` runs ``git log -G`` on that commit.

History search is git's own pickaxe, whose dialect is POSIX extended, not Python's (``\\d`` and
look-aheads are not available there). The file name filter is always case-insensitive; "ignore case"
applies to the content only. The folder is a literal path prefix.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from git import GitCommandError, Repo

from core.domain_exceptions import ServiceBusyError, UpstreamTimeoutError, ValidationFailedError
from core.regex_isolated import RegexOutcome
from services.git import file_browser_service as browser
from services.git.commit_info import LITERAL_PATHSPEC
from services.git.paths import validate_relative_glob
from services.git.safe_read import SafeReadError, read_text_under

MAX_PATTERN_CHARS = 256
MAX_FILES = 5000
MAX_FILE_BYTES = 1024 * 1024
MAX_TOTAL_BYTES = 32 * 1024 * 1024
CHUNK_FILES = 50
CHUNK_BYTES = 512 * 1024
MAX_HITS = 500
MAX_LINES_PER_FILE = 3
MAX_HISTORY_COMMITS = 500
SCAN_BUDGET_SECONDS = 25.0
GIT_LOG_TIMEOUT_SECONDS = 20.0

# One regex job for ``core.regex_isolated.run_regex``; the router bridges it to the async runner.
RegexRunner = Callable[[dict[str, Any]], RegexOutcome]


@dataclass(frozen=True)
class CollectedTexts:
    """Texts read from the tree, ready for the regex child."""

    files: list[tuple[str, str]]
    skipped: int  # links, binary / non-UTF-8 files and files over the size cap: never searched
    truncated: bool


@dataclass
class ScanResult:
    hits: list[dict[str, Any]] = field(default_factory=list)
    stopped_files: int = 0  # files the search gave up on (too slow, or the child was killed)
    truncated: bool = False


def clean_pattern(pattern: str) -> str:
    if not pattern.strip():
        raise ValidationFailedError("The regular expression is empty")
    if len(pattern) > MAX_PATTERN_CHARS or "\x00" in pattern or "\n" in pattern:
        raise ValidationFailedError("The regular expression is too long or not a single line")
    return pattern


def _directory(directory: str) -> str:
    """The folder as a clean ``a/b`` prefix ("" for the whole repository)."""
    text = directory.replace("\\", "/").strip("/")
    try:
        return validate_relative_glob(text, field="directory", allow_empty=True)
    except ValueError as exc:
        raise ValidationFailedError("invalid directory") from exc


def _name_filter(file_filter: str) -> Callable[[str], bool]:
    text = file_filter.strip()
    if not text:
        return lambda _path: True
    return browser.path_matcher(text, False)


def collect_current(root: Path, *, directory: str, file_filter: str) -> CollectedTexts:
    """Texts of the visible regular UTF-8 files that pass the folder and file name filter."""
    prefix = _directory(directory)
    prefix = f"{prefix}/" if prefix else ""
    passes = _name_filter(file_filter)
    root = root.resolve()
    repo = Repo(root)
    try:
        paths = [p for p in browser.visible_paths(repo) if p.startswith(prefix) and passes(p)]
    finally:
        repo.close()
    truncated = len(paths) > MAX_FILES
    files: list[tuple[str, str]] = []
    skipped = 0
    total = 0
    for path in paths[:MAX_FILES]:
        try:
            # Opens every component without following a link, even one swapped in meanwhile.
            text, cut = read_text_under(
                root, path, max_chars=MAX_FILE_BYTES, max_bytes=MAX_FILE_BYTES
            )
        except SafeReadError:
            skipped += 1
            continue
        if cut:  # never search a part of a file and call the file scanned
            skipped += 1
            continue
        total += len(text)
        if total > MAX_TOTAL_BYTES:
            truncated = True
            break
        files.append((path, text))
    return CollectedTexts(files, skipped, truncated)


def _chunks(files: list[tuple[str, str]]):
    chunk: list[tuple[str, str]] = []
    size = 0
    for item in files:
        if chunk and (len(chunk) >= CHUNK_FILES or size + len(item[1]) > CHUNK_BYTES):
            yield chunk
            chunk, size = [], 0
        chunk.append(item)
        size += len(item[1])
    if chunk:
        yield chunk


def _job(pattern: str, ignore_case: bool, items: list[dict[str, str]]) -> dict[str, Any]:
    return {
        "op": "search_lines",
        "pattern": pattern,
        "flags": {"case_insensitive": ignore_case},
        "items": items,
        "max_lines": MAX_LINES_PER_FILE,
    }


def _is_invalid(outcome: RegexOutcome) -> bool:
    # The worker's wording for a pattern that does not compile (pinned by the router test).
    return (outcome.error or "").startswith("invalid")


def scan_texts(
    collected: CollectedTexts, pattern: str, *, ignore_case: bool, run: RegexRunner
) -> ScanResult:
    """Matching lines per file.

    A pattern that does not compile is a 400 even when there is nothing to scan (one empty job
    compiles it). A busy runner is a 503: nothing was searched. A file the child stopped counts in
    ``stopped_files``; a killed child ends the scan as ``truncated`` (its chunk counts as stopped).
    """
    result = ScanResult(truncated=collected.truncated)
    if not collected.files:
        outcome = run(_job(pattern, ignore_case, []))
        if not outcome.ok and _is_invalid(outcome):
            raise ValidationFailedError("The regular expression is not valid")
        return result
    deadline = time.monotonic() + SCAN_BUDGET_SECONDS
    for chunk in _chunks(collected.files):
        if time.monotonic() > deadline:
            result.truncated = True
            break
        outcome = run(_job(pattern, ignore_case, [{"id": p, "text": t} for p, t in chunk]))
        if outcome.busy:
            raise ServiceBusyError("The search is busy; try again in a moment")
        if not outcome.ok:
            if _is_invalid(outcome):
                raise ValidationFailedError("The regular expression is not valid")
            result.stopped_files += len(chunk)  # the child was killed: these were not searched
            result.truncated = True
            break
        for row in outcome.result:
            if row.get("stopped"):
                result.stopped_files += 1
                continue
            for number, line in row["lines"]:
                if len(result.hits) >= MAX_HITS:
                    result.truncated = True
                    return result
                result.hits.append(
                    {"path": row["id"], "line_number": number, "line": line, "commit": None}
                )
    return result


def history_head(root: Path) -> str:
    """The commit the checkout is on, read under the lease; the log then runs on it without."""
    repo = Repo(root.resolve())
    try:
        return repo.head.commit.hexsha
    except ValueError as exc:  # no commit yet
        raise ValidationFailedError("The repository has no commits") from exc
    finally:
        repo.close()


def _parse_log(output: str) -> list[tuple[dict[str, Any], list[tuple[str, str]]]]:
    """Commits of ``git log -z --name-status --no-renames --format=%x01%H%x1f%P%x1f%cI%x1f%s``.

    ``-z`` prints raw paths (no quoting, whatever ``core.quotepath`` says): a block is the
    commit line, a NUL, a newline, then ``status NUL path NUL`` pairs.
    """
    commits = []
    for block in output.split("\x01"):
        if not block.strip("\0\n"):
            continue
        head, _, rest = block.partition("\0")
        full, parents, date, message = (head.split("\x1f", 3) + ["", "", ""])[:4]
        tokens = rest.lstrip("\n").split("\0")
        changes = [
            (tokens[i][:1], tokens[i + 1])
            for i in range(0, len(tokens) - 1, 2)
            if tokens[i] and tokens[i + 1]
        ]
        parent = parents.split()[0] if parents.split() else None
        commit = {
            "hash": full,
            "short_hash": full[:8],
            "date": date,
            "message": message,
            "parent": parent,
        }
        commits.append((commit, changes))
    return commits


def _log_error(exc: GitCommandError) -> Exception:
    stderr = str(exc.stderr or "")
    if exc.status == -9 or "Timeout:" in stderr:
        return UpstreamTimeoutError("The history search took too long; narrow the folder or filter")
    if "invalid regex" in stderr:
        return ValidationFailedError("The regular expression is not valid for history search")
    return exc  # an unexpected git failure stays a 500 (logged by the router), not a "bad pattern"


def search_history(
    root: Path,
    head: str,
    pattern: str,
    *,
    directory: str,
    file_filter: str,
    ignore_case: bool,
) -> ScanResult:
    """Commits up to *head* where a line matching *pattern* was added or removed
    (``git log -G``), one hit per file of the commit.

    ``commit.view_ref`` is the revision to open: the commit itself, or its parent when the commit
    deleted the file (``None`` for a deleted file of a root commit).
    """
    prefix = _directory(directory)
    passes = _name_filter(file_filter)
    args = ["-z", f"-G{pattern}", f"--max-count={MAX_HISTORY_COMMITS + 1}", "--no-renames"]
    if ignore_case:
        args.append("--regexp-ignore-case")
    args += ["--name-status", "--format=%x01%H%x1f%P%x1f%cI%x1f%s", head, "--"]
    if prefix:
        args.append(f"{LITERAL_PATHSPEC}{prefix}/")
    repo = Repo(root.resolve())
    try:
        output = repo.git.log(*args, kill_after_timeout=GIT_LOG_TIMEOUT_SECONDS)
    except GitCommandError as exc:
        raise _log_error(exc) from exc
    finally:
        repo.close()
    result = ScanResult()
    commits = _parse_log(output)
    if len(commits) > MAX_HISTORY_COMMITS:
        result.truncated = True
        commits = commits[:MAX_HISTORY_COMMITS]
    for commit, changes in commits:
        for status, path in changes:
            if not passes(path):
                continue
            if len(result.hits) >= MAX_HITS:
                result.truncated = True
                return result
            view_ref = commit["parent"] if status == "D" else commit["hash"]
            result.hits.append(
                {
                    "path": path,
                    "line_number": None,
                    "line": None,
                    "commit": {**commit, "view_ref": view_ref, "change": status},
                }
            )
    return result

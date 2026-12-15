"""Read side of the Git Files browser: tree, directory listing, file content, history, glob search.

Every function takes the *root* of a checked-out working tree and must be called inside
``services.git.sync.git_checkout`` (which holds the repository lease). Path containment and
symlink refusal come from ``services.git.paths`` / ``services.git.safe_read``; nothing here
follows a link or reads below ``.git``. Blocking: call from a worker thread.
"""

from __future__ import annotations

import fnmatch
import glob
import os
import re
import stat
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from git import BadName, GitCommandError, Repo

from core.domain_exceptions import NotFoundError, ValidationFailedError
from services.git.commit_info import LITERAL_PATHSPEC
from services.git.paths import is_contained_regular_file, validate_relative_glob
from services.git.safe_read import SafeReadError, open_file_under, read_text_under

GIT_DIR = ".git"
MAX_VIEW_BYTES = 2 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024
MAX_TREE_DIRECTORIES = 5000
MAX_TREE_DEPTH = 64
MAX_DIRECTORY_FILES = 1000
MAX_SEARCH_RESULTS = 500
MAX_SEARCH_SCAN = 100_000
MAX_HISTORY_COMMITS = 200
# Last-commit data of a listing comes from one pass over the newest commits; a file not touched
# in them falls back to its own lookup (at most this many per listing).
HISTORY_SCAN_COMMITS = 2000
MAX_LAST_COMMIT_FALLBACKS = 200

_SAFE_READ_MESSAGES = {
    "missing": "File not found",
    "not_utf8": "File is not a text file",
    "too_large": "File is too large to display",
    "not_regular": "Path is not a regular file",
}


@dataclass(frozen=True)
class FileContent:
    path: str
    ref: str | None
    content: str
    size: int


def _clean_path(value: str, *, field: str = "path", allow_empty: bool = False) -> str:
    try:
        return validate_relative_glob(value, field=field, allow_empty=allow_empty).strip("/")
    except ValueError as exc:
        raise ValidationFailedError(str(exc)) from exc


def _translate(exc: SafeReadError) -> Exception:
    message = _SAFE_READ_MESSAGES.get(exc.code, "File cannot be read")
    if exc.code == "missing":
        return NotFoundError(message)
    return ValidationFailedError(message)


def _commit_for_ref(repo: Repo, ref: str):
    try:
        return repo.commit(ref)
    except (BadName, ValueError, GitCommandError) as exc:
        raise ValidationFailedError("unknown revision") from exc


def _blob_at(repo: Repo, ref: str, path: str):
    commit = _commit_for_ref(repo, ref)
    try:
        blob = commit.tree / path
    except KeyError:
        raise NotFoundError("File not found at that revision") from None
    if blob.type != "blob" or stat.S_ISLNK(blob.mode):
        raise ValidationFailedError("Path is not a regular file")
    return blob


def _commit_summary(commit: Any) -> dict[str, Any]:
    return {
        "hash": commit.hexsha,
        "short_hash": commit.hexsha[:8],
        "message": commit.message.strip().splitlines()[0] if commit.message.strip() else "",
        "author": commit.author.name or "",
        "date": commit.committed_datetime.isoformat(),
    }


def _empty_commit() -> dict[str, Any]:
    return {"hash": "", "short_hash": "", "message": "", "author": "", "date": ""}


def last_commit_info(repo: Repo, relative: str) -> dict[str, Any]:
    """Summary of the newest commit touching *relative* (literal pathspec, no glob/class magic)."""
    commit = next(repo.iter_commits(paths=f"{LITERAL_PATHSPEC}{relative}", max_count=1), None)
    return _commit_summary(commit) if commit is not None else _empty_commit()


_LOG_MARK = "\x01"
_LOG_SEP = "\x02"
_LOG_FORMAT = f"{_LOG_MARK}%H{_LOG_SEP}%an{_LOG_SEP}%cI{_LOG_SEP}%s"


def _summary_from_log(fields: list[str]) -> dict[str, Any]:
    sha, author, date, subject = fields
    return {
        "hash": sha,
        "short_hash": sha[:8],
        "message": subject,
        "author": author,
        "date": date,
    }


def _scan_history(repo: Repo, wanted: set[str]) -> dict[str, dict[str, Any]]:
    """Newest commit of each wanted path from one ``git log --name-only`` pass (stops early)."""
    found: dict[str, dict[str, Any]] = {}
    process = subprocess.Popen(  # noqa: S603 - fixed argument list, no shell
        [  # noqa: S607 - git from PATH, like GitPython
            "git", "-C", str(repo.working_dir), "-c", "core.quotepath=false", "log", "--no-color",
            "--no-renames", "--name-only", f"--format={_LOG_FORMAT}",
            "-n", str(HISTORY_SCAN_COMMITS),
        ],  # fmt: skip
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        current: dict[str, Any] | None = None
        stream = process.stdout
        if stream is None:  # pragma: no cover - stdout is a pipe
            return found
        for line in stream:
            line = line.rstrip("\n")
            if line.startswith(_LOG_MARK):
                fields = line[1:].split(_LOG_SEP, 3)
                current = _summary_from_log(fields) if len(fields) == 4 else None
            elif line and current is not None and line in wanted and line not in found:
                found[line] = current
                if len(found) == len(wanted):
                    break
    finally:
        process.kill()
        process.wait()
    return found


def last_commits(repo: Repo, relatives: list[str]) -> dict[str, dict[str, Any]]:
    """``last_commit_info`` for many paths without one ``git log`` per path."""
    wanted = set(relatives)
    found = _scan_history(repo, wanted) if wanted else {}
    missing = [p for p in relatives if p not in found]
    for relative in missing[:MAX_LAST_COMMIT_FALLBACKS]:
        found[relative] = last_commit_info(repo, relative)
    return {p: found.get(p) or _empty_commit() for p in relatives}


def _visible_paths(repo: Repo) -> list[str]:
    """Tracked and untracked-but-not-ignored paths, sorted; ignored files stay out."""
    raw = repo.git.ls_files("-z", "--cached", "--others", "--exclude-standard")
    return sorted({p for p in raw.split("\0") if p and not p.startswith(f"{GIT_DIR}/")})


def visible_paths(repo: Repo) -> list[str]:
    """Public name of ``_visible_paths`` for the regex search (one listing, not a copy)."""
    return _visible_paths(repo)


def _entries(repo: Repo, root: Path, relatives: list[str]) -> list[dict[str, Any]]:
    commits = last_commits(repo, relatives)
    return [
        {
            "name": relative.rsplit("/", 1)[-1],
            "path": relative,
            "size": (root / relative).stat().st_size,
            "last_commit": commits[relative],
        }
        for relative in relatives
    ]


def build_tree(root: Path) -> dict[str, Any]:
    """Directories that hold visible files, sorted; built iteratively (no recursion limit)."""
    root = root.resolve()
    repo = Repo(root)
    try:
        paths = _visible_paths(repo)
    finally:
        repo.close()
    directories: set[str] = set()
    truncated = False
    for path in paths:
        parts = path.split("/")[:-1]
        if len(parts) > MAX_TREE_DEPTH:
            truncated = True
            parts = parts[:MAX_TREE_DEPTH]
        for depth in range(1, len(parts) + 1):
            directories.add("/".join(parts[:depth]))
    nodes: dict[str, dict[str, Any]] = {"": {"name": "", "path": "", "children": []}}
    # shallow first, so a parent always exists and the cap cuts the deepest directories
    for directory in sorted(directories, key=lambda d: (d.count("/"), d.lower())):
        if len(nodes) - 1 >= MAX_TREE_DIRECTORIES:
            truncated = True
            break
        parent, _, name = directory.rpartition("/")
        node = {"name": name, "path": directory, "children": []}
        nodes[directory] = node
        nodes[parent]["children"].append(node)
    for node in nodes.values():
        node["children"].sort(key=lambda child: child["name"].lower())
    return {**nodes[""], "truncated": truncated}


def list_directory(root: Path, directory: str) -> dict[str, Any]:
    """Regular files directly in *directory* with size and last commit; at most 1000."""
    relative = _clean_path(directory, field="dir", allow_empty=True)
    root = root.resolve()
    target = root / relative if relative else root
    cursor = root
    for part in Path(relative).parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise ValidationFailedError("Path is a symbolic link")
    if not target.is_dir():
        raise NotFoundError("Directory not found")
    prefix = f"{relative}/" if relative else ""
    repo = Repo(root)
    try:
        names = sorted(
            (
                p
                for p in _visible_paths(repo)
                if p.startswith(prefix)
                and "/" not in p[len(prefix) :]
                and is_contained_regular_file(root, root / p)
            ),
            key=str.lower,
        )
        files = _entries(repo, root, names[:MAX_DIRECTORY_FILES])
    finally:
        repo.close()
    return {"dir": relative, "files": files, "truncated": len(names) > MAX_DIRECTORY_FILES}


def _matcher(pattern: str, case_sensitive: bool) -> Callable[[str], bool]:
    """Predicate over a repository-relative POSIX path.

    A pattern with a ``/`` is a path glob (``*`` stays inside one directory, ``**`` spans
    directories). One without is matched against the file name *and* the whole path, with ``*``
    allowed to span directories, so ``*.cfg`` finds every config and ``*City A*`` finds every file
    below a directory called "City A".
    """
    flags = 0 if case_sensitive else re.IGNORECASE
    if "/" in pattern:
        compiled = re.compile(glob.translate(pattern, recursive=True, include_hidden=True), flags)
        return lambda path: compiled.match(path) is not None
    compiled = re.compile(fnmatch.translate(pattern), flags)
    return lambda path: (
        compiled.match(path) is not None or compiled.match(path.rsplit("/", 1)[-1]) is not None
    )


def path_matcher(pattern: str, case_sensitive: bool) -> Callable[[str], bool]:
    """Public name of ``_matcher`` for the regex search's file name filter."""
    return _matcher(pattern, case_sensitive)


def search_files(root: Path, pattern: str, case_sensitive: bool = False) -> dict[str, Any]:
    """Glob search over the visible files; case-insensitive unless *case_sensitive*.

    ``truncated`` is true when more than 500 paths matched *or* the scan cap stopped the search
    before every path was looked at.
    """
    clean = _clean_path(pattern, field="pattern")
    root = root.resolve()
    matches_pattern = _matcher(clean, case_sensitive)
    repo = Repo(root)
    try:
        paths = _visible_paths(repo)
        truncated = len(paths) > MAX_SEARCH_SCAN
        matches: list[str] = []
        for path in paths[:MAX_SEARCH_SCAN]:
            if matches_pattern(path) and is_contained_regular_file(root, root / path):
                matches.append(path)
                if len(matches) > MAX_SEARCH_RESULTS:
                    truncated = True
                    break
        files = _entries(repo, root, matches[:MAX_SEARCH_RESULTS])
    finally:
        repo.close()
    return {"pattern": clean, "files": files, "truncated": truncated}


def read_file(root: Path, path: str, ref: str | None = None) -> FileContent:
    """Text of a file in the working tree, or at commit *ref*."""
    relative = _clean_path(path)
    if ref:
        repo = Repo(root)
        try:
            blob = _blob_at(repo, ref, relative)
            if blob.size > MAX_VIEW_BYTES:
                raise ValidationFailedError(_SAFE_READ_MESSAGES["too_large"])
            data = blob.data_stream.read()
        finally:
            repo.close()
        try:
            return FileContent(relative, ref, data.decode("utf-8"), len(data))
        except UnicodeDecodeError:
            raise ValidationFailedError(_SAFE_READ_MESSAGES["not_utf8"]) from None
    try:
        text, _ = read_text_under(
            root, relative, max_chars=MAX_VIEW_BYTES, max_bytes=MAX_VIEW_BYTES
        )
    except SafeReadError as exc:
        raise _translate(exc) from exc
    return FileContent(relative, None, text, len(text.encode("utf-8")))


def read_bytes(root: Path, path: str, ref: str | None = None) -> bytes:
    """Raw bytes for a download (working tree or commit *ref*), capped at 25 MB."""
    relative = _clean_path(path)
    if ref:
        repo = Repo(root)
        try:
            blob = _blob_at(repo, ref, relative)
            if blob.size > MAX_DOWNLOAD_BYTES:
                raise ValidationFailedError("File is too large to download")
            return blob.data_stream.read()
        finally:
            repo.close()
    try:
        with open_file_under(root, relative) as fd:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise SafeReadError("not_regular")
            if info.st_size > MAX_DOWNLOAD_BYTES:
                raise ValidationFailedError("File is too large to download")
            with os.fdopen(fd, "rb", closefd=False) as handle:
                data = handle.read(MAX_DOWNLOAD_BYTES + 1)
            if len(data) > MAX_DOWNLOAD_BYTES:  # grew after fstat
                raise ValidationFailedError("File is too large to download")
            return data
    except SafeReadError as exc:
        raise _translate(exc) from exc


def repo_file_history(repo: Repo, relative: str) -> dict[str, Any]:
    """Commits of an open *repo* touching *relative*, newest first (new, edit or deleted).

    The caller owns *repo* (and closes it); ``relative`` must already be a clean repository path.
    """
    commits = list(
        repo.iter_commits(paths=f"{LITERAL_PATHSPEC}{relative}", max_count=MAX_HISTORY_COMMITS + 1)
    )
    if not commits:
        raise NotFoundError("No history for this file")
    entries = [
        {**_commit_summary(commit), "type": _change_type(commit, relative)}
        for commit in commits[:MAX_HISTORY_COMMITS]
    ]
    return {
        "path": relative,
        "commits": entries,
        "truncated": len(commits) > MAX_HISTORY_COMMITS,
    }


def file_history(root: Path, path: str) -> dict[str, Any]:
    """``repo_file_history`` of the working tree at *root*."""
    relative = _clean_path(path)
    repo = Repo(root)
    try:
        return repo_file_history(repo, relative)
    finally:
        repo.close()


def _change_type(commit: Any, relative: str) -> str:
    try:
        _ = commit.tree / relative
    except KeyError:
        return "deleted"
    if not commit.parents:
        return "new"
    try:
        _ = commit.parents[0].tree / relative
    except KeyError:
        return "new"
    return "edit"

"""The newest commit of many files, read with one walk of the history.

``services/git/commit_info.last_commit_of`` walks once per file; for every device of a repository
that is too slow. Blocking: call from a worker thread.
"""

from __future__ import annotations

import subprocess
from collections.abc import Collection, Iterable
from datetime import UTC, datetime
from pathlib import Path

from git import Repo

_MARK = "\x01"


def newest_commit_times(root: Path, paths: Collection[str]) -> dict[str, datetime]:
    """Commit time of the newest commit touching each of ``paths``; a path without a commit is
    left out. Raises when ``root`` is not a repository or the history cannot be read."""
    wanted = set(paths)
    repo = Repo(root)
    try:
        if not wanted or not repo.head.is_valid():
            return {}
    finally:
        repo.close()
    command = ["git", "-C", str(root), "-c", "core.quotepath=off", "log"]
    command += ["--format=%x01%ct", "--name-only", "--no-renames"]
    # stderr is discarded: an unread pipe that fills up would block git and this thread.
    process = subprocess.Popen(  # noqa: S603 - fixed arguments, the root is a checkout of ours
        command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    )
    try:
        assert process.stdout is not None  # noqa: S101 - stdout=PIPE above
        found = _read(process.stdout, wanted)
        if wanted and process.wait() != 0:
            raise OSError("the git history could not be read")
        return found
    finally:
        if process.poll() is None:  # stopped early: everything was found, or reading failed
            process.kill()
            process.wait()
        close = getattr(process.stdout, "close", None)
        if close is not None:
            close()


def _read(lines: Iterable[bytes], wanted: set[str]) -> dict[str, datetime]:
    """Consumes ``wanted`` as its paths are found, and stops when none is left."""
    found: dict[str, datetime] = {}
    when: datetime | None = None
    for raw in lines:
        line = raw.decode("utf-8", errors="replace").rstrip("\n")
        if line.startswith(_MARK):
            when = datetime.fromtimestamp(int(line[1:]), UTC)
        elif line in wanted and when is not None:
            found[line] = when
            wanted.discard(line)
            if not wanted:
                break
    return found

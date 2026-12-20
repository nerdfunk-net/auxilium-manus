"""Git Files browser: tree, directory listing, file view/download/history, glob search, edit.

Thin router over ``services.git.file_browser_service`` (reads, under the repository lease via
``git_checkout(refresh=False)``: the local checkout, refreshed by the Sync button) and
``services.git.file_save_service`` (commit + push). Paths are query parameters.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote

import anyio.from_thread
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

import service_factory
from core.auth import get_current_user, require_permission
from core.database import get_db
from core.domain_exceptions import DomainError, NotFoundError, ValidationFailedError
from core.models.users import User
from core.rate_limit import rate_limited
from core.regex_isolated import RegexOutcome, run_regex
from core.safe_http_errors import client_error_message, raise_internal_server_error
from models.git import FileSaveRequest, RegexSearchRequest
from services.git import file_browser_service as browser
from services.git import regex_search_service as regex_search
from services.git.failure import GitOperationError
from services.git.file_save_service import LocalCommitError, save_file
from services.git.refs import validate_branch_name
from services.git.repository_service import GitRepositoryService
from services.git.sync import git_checkout
from services.git.write_policy import assert_may_write_repository

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/git/{repo_id}",
    tags=["git-browser"],
    dependencies=[Depends(require_permission("git.files", "read"))],
)

_Path = Query(min_length=1, max_length=1024)


def _repository(repo_id: int, db: Session) -> dict[str, Any]:
    repository = GitRepositoryService(db).get_repository(repo_id)
    if repository is None:
        raise NotFoundError("Repository not found")
    if not repository.get("is_active"):
        raise ValidationFailedError("Repository is inactive")
    return repository


def _ref(ref: str | None) -> str | None:
    if not ref:
        return None
    try:
        return validate_branch_name(ref)
    except ValueError as exc:
        raise ValidationFailedError("invalid revision") from exc


def _read[T](repo_id: int, db: Session, action: str, work: Callable[[Any], T]) -> T:
    repository = _repository(repo_id, db)
    try:
        with git_checkout(repository, refresh=False) as root:
            return work(root)
    except HTTPException, DomainError:
        raise
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, client_error_message(exc)) from exc
    except Exception as exc:
        raise_internal_server_error(logger, f"Git files {action} failed", exc)


@router.get("/tree")
def get_tree(repo_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    return _read(repo_id, db, "tree", browser.build_tree)


@router.get(
    "/files",
    dependencies=[Depends(rate_limited("git-file-list", attempts=120, window_seconds=60))],
)
def list_files(
    repo_id: int,
    dir: str = Query(default="", max_length=1024),  # noqa: A002
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return _read(repo_id, db, "list", lambda root: browser.list_directory(root, dir))


@router.get("/file")
def get_file(
    repo_id: int, path: str = _Path, ref: str | None = None, db: Session = Depends(get_db)
) -> dict[str, Any]:
    revision = _ref(ref)

    def work(root):
        content = browser.read_file(root, path, revision)
        return {
            "path": content.path,
            "ref": content.ref,
            "content": content.content,
            "size": content.size,
            "last_commit": _last_commit(root, content.path) if revision is None else None,
        }

    return _read(repo_id, db, "view", work)


def _last_commit(root, relative: str) -> dict[str, Any]:
    from git import Repo

    repo = Repo(root)
    try:
        return browser.last_commit_info(repo, relative)
    finally:
        repo.close()


@router.get(
    "/file/download",
    dependencies=[Depends(rate_limited("git-file-download", attempts=60, window_seconds=60))],
)
def download_file(
    repo_id: int, path: str = _Path, ref: str | None = None, db: Session = Depends(get_db)
) -> Response:
    revision = _ref(ref)
    data = _read(repo_id, db, "download", lambda root: browser.read_bytes(root, path, revision))
    name = PurePosixPath(path).name or "download"
    ascii_name = "".join(c if c.isalnum() or c in "._-" else "_" for c in name)
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"
            ),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/file/history")
def get_history(repo_id: int, path: str = _Path, db: Session = Depends(get_db)) -> dict[str, Any]:
    return _read(repo_id, db, "history", lambda root: browser.file_history(root, path))


@router.get(
    "/search",
    dependencies=[Depends(rate_limited("git-file-search", attempts=60, window_seconds=60))],
)
def search(
    repo_id: int,
    pattern: str = Query(min_length=1, max_length=256),
    case_sensitive: bool = False,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return _read(
        repo_id, db, "search", lambda root: browser.search_files(root, pattern, case_sensitive)
    )


def _run_regex_job(request: dict[str, Any]) -> RegexOutcome:
    """Run one regex job in the killable child from this (threadpool) request thread."""
    return anyio.from_thread.run(run_regex, request)


def _unlocked[T](action: str, work: Callable[[], T]) -> T:
    """Run slow work after the repository lease was released, with the same error mapping."""
    try:
        return work()
    except HTTPException, DomainError:
        raise
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, client_error_message(exc)) from exc
    except Exception as exc:
        raise_internal_server_error(logger, f"Git files {action} failed", exc)


@router.post(
    "/regex-search",
    dependencies=[Depends(rate_limited("git-file-regex-search", attempts=20, window_seconds=60))],
)
def regex_search_files(
    repo_id: int, body: RegexSearchRequest, db: Session = Depends(get_db)
) -> dict[str, Any]:
    """The lease is held only to read the tree (or name the commit); the regex and ``git log``
    run after it is released, so a slow search never blocks a sync, a save or another reader."""
    pattern = regex_search.clean_pattern(body.pattern)
    if body.include_history:
        root_and_head = _read(
            repo_id, db, "regex search", lambda root: (root, regex_search.history_head(root))
        )
        found = _unlocked(
            "regex search",
            lambda: regex_search.search_history(
                root_and_head[0],
                root_and_head[1],
                pattern,
                directory=body.directory,
                file_filter=body.file_filter,
                ignore_case=body.ignore_case,
            ),
        )
        files_scanned = skipped = None
    else:
        collected = _read(
            repo_id,
            db,
            "regex search",
            lambda root: regex_search.collect_current(
                root, directory=body.directory, file_filter=body.file_filter
            ),
        )
        found = _unlocked(
            "regex search",
            lambda: regex_search.scan_texts(
                collected, pattern, ignore_case=body.ignore_case, run=_run_regex_job
            ),
        )
        files_scanned, skipped = len(collected.files), collected.skipped
    return {
        "mode": "history" if body.include_history else "current",
        "hits": found.hits,
        "truncated": found.truncated,
        "stopped_files": found.stopped_files,
        "files_scanned": files_scanned,
        "skipped_files": skipped,
    }


@router.put(
    "/file",
    dependencies=[
        Depends(require_permission("git.files", "write")),
        Depends(rate_limited("git-file-write", attempts=20, window_seconds=60)),
    ],
)
def put_file(
    repo_id: int,
    request: FileSaveRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    repository = _repository(repo_id, db)
    assert_may_write_repository(db, current_user.id, repository)
    try:
        result = save_file(
            repository,
            path=request.path,
            content=request.content,
            message=request.message,
            base_commit=request.base_commit,
            username=current_user.username,
            git_service=service_factory.build_git_service(),
        )
    except HTTPException, DomainError:
        raise
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, client_error_message(exc)) from exc
    except LocalCommitError as exc:
        logger.warning("Git file commit failed for repository %s: %s", repo_id, exc)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Committing the change in the local checkout failed; nothing was pushed",
        ) from exc
    except GitOperationError as exc:
        logger.warning("Git file save failed for repository %s: %s", repo_id, exc)
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            (
                "Saving to the git remote failed (the local commit, if any, was rolled back); "
                "sync the repository and try again"
            ),
        ) from exc
    except Exception as exc:
        raise_internal_server_error(logger, "Git files save failed", exc)
    return {
        "path": result.path,
        "commit_sha": result.commit_sha,
        "pushed": result.pushed,
        "message": result.message,
    }

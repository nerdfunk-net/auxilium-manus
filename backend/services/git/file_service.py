"""Git file read operations: parsed (YAML) file content (history: ``file_browser_service``)."""

from __future__ import annotations

import logging
import os
from typing import Any

import yaml

from core.domain_exceptions import (
    DomainError,
    NotFoundError,
    ValidationFailedError,
)
from core.safe_http_errors import raise_internal_server_error
from services.git.paths import repo_path as git_repo_path
from services.git.paths import resolve_within_repo
from services.git.repository_service import GitRepositoryService

logger = logging.getLogger(__name__)


class GitFileService:
    """Read-only operations on files within a managed Git repository."""

    def __init__(self, repos: GitRepositoryService | None = None) -> None:
        self._repos = repos or GitRepositoryService()

    def get_file_content_parsed(
        self,
        repo_id: int,
        path: str,
        username: str | None = None,
    ) -> dict[str, Any]:
        """Return file content and its parsed representation (YAML)."""
        try:
            repository = self._repos.get_repository(repo_id)
            if not repository:
                raise NotFoundError("Repository not found")

            repo_path = git_repo_path(repository)

            if not os.path.exists(repo_path):
                raise NotFoundError("Repository directory not found")

            file_path_resolved = str(resolve_within_repo(repo_path, path))

            if not os.path.exists(file_path_resolved):
                raise NotFoundError(f"File not found: {path}")

            if not os.path.isfile(file_path_resolved):
                raise ValidationFailedError(f"Path is not a file: {path}")

            try:
                with open(file_path_resolved, encoding="utf-8") as f:
                    content = f.read()
            except UnicodeDecodeError:
                raise ValidationFailedError(f"File is not a text file: {path}") from None

            try:
                parsed = yaml.safe_load(content)
            except yaml.YAMLError as e:
                logger.info("YAML parse error for %s: %s", path, e, exc_info=True)
                raise ValidationFailedError("YAML parse error") from e

            if username:
                logger.info(
                    "User %s parsed YAML file %s from repository %s",
                    username,
                    path,
                    repository["name"],
                )

            return {"parsed": parsed, "file_path": path}

        except DomainError:
            raise
        except Exception as e:
            raise_internal_server_error(logger, "Error parsing file content", e)

"""The one git repository of category ``templates``: the user's TextFSM and TTP templates.

Nothing is pulled here (the user syncs on the Git Repositories page). Read inside the block: the
repository lease is held for it, so a sync never changes the files half-way.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from core.database import get_db_session
from services.git.repository_service import GitRepositoryService
from services.git.tree_scope import git_work_tree

logger = logging.getLogger(__name__)

CATEGORY = "templates"


class CustomTemplatesError(ValueError):
    """The templates repository is configured but unusable. The message is safe to show."""


def find_repository() -> dict[str, Any] | None:
    """The one active ``templates`` repository, or ``None``."""
    db = get_db_session()
    try:
        found = GitRepositoryService(db).get_repositories(category=CATEGORY, active_only=True)
    finally:
        db.close()
    if len(found) > 1:
        raise CustomTemplatesError(
            "More than one Git repository of category 'templates' is active; keep one"
        )
    return found[0] if found else None


@contextmanager
def templates_checkout() -> Iterator[tuple[str, Path] | None]:
    """``(repository name, local root)``, or ``None`` without a templates repository."""
    repository = find_repository()
    if repository is None:
        yield None
        return
    name = str(repository.get("name"))
    try:
        # ``never``: the user decides when to sync. A missing clone is still made.
        with git_work_tree(repository, sync="never") as tree:
            yield name, tree.path
    except CustomTemplatesError:
        raise
    except Exception as exc:  # clone, lock or URL problem: the details go to the log only
        logger.warning("The templates repository could not be opened", exc_info=True)
        raise CustomTemplatesError(
            f"The templates repository '{name}' could not be opened; try Sync"
        ) from exc

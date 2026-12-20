"""Who may edit files directly in which repository (doc/plans/ENFORCE_RBAC.md).

``git.files:write`` commits and pushes a file to a repository's configured branch with the
repository's own credential. For most repositories that is just editing a file. For a repository
whose category is *sensitive* it is more: the files are read back as code or as the definition of
what runs, so a direct edit is kept with an administrator. Reading stays ``git.files:read``, and
the review gate of the CI/CD pipeline (a change request, a reviewed commit) is a different route.

Only ``templates`` has a consumer verified in the code: the TextFSM and TTP templates it holds are
loaded by the parsers, and a TTP template is code that runs in the ``ttp-shim``
(``doc/TTP_INTEGRATION.md``). The others are protected by what they are named for: workflow
definitions (``workflows``), custom step and agent code (``workflow_steps``, ``agent``) and the
staged deploy content (``cicd_pipeline``).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from core.domain_exceptions import AccessDeniedError
from services.auth.rbac_service import ADMIN_ROLE_NAME, RBACService

SENSITIVE_WRITE_CATEGORIES: frozenset[str] = frozenset(
    {"templates", "agent", "workflow_steps", "workflows", "cicd_pipeline"}
)


def _category(repository: Mapping[str, Any]) -> str:
    # ``GitCategory`` is a ``StrEnum``, so a member and its value are the same string.
    return str(repository.get("category") or "").strip().lower()


def is_sensitive_repository(repository: Mapping[str, Any]) -> bool:
    return _category(repository) in SENSITIVE_WRITE_CATEGORIES


def write_denial(db: Session, user_id: int | None, repository: Mapping[str, Any]) -> str | None:
    """Why ``user_id`` (``None``: nobody) may not write this repository directly, else ``None``.

    The caller has already checked ``git.files:write``; this adds the administrator requirement for
    a sensitive category. An ordinary repository never reads the user's roles.
    """
    if not is_sensitive_repository(repository):
        return None
    if user_id is not None and RBACService(db).has_role(user_id, ADMIN_ROLE_NAME):
        return None
    return (
        f"Writing to a '{_category(repository)}' repository needs the administrator role: "
        "its files are used as code or as the definition of what runs. Change it through its "
        "git repository, or ask an administrator."
    )


def assert_may_write_repository(
    db: Session, user_id: int, repository: Mapping[str, Any]
) -> None:
    """Raise unless ``user_id`` may edit files directly in this repository."""
    denial = write_denial(db, user_id, repository)
    if denial is not None:
        raise AccessDeniedError(denial)

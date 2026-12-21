"""ENFORCE_RBAC phase 7: some repositories hold code, so only an administrator edits them directly.

``git.files:write`` lets a user commit and push a file to a repository's configured branch with the
repository's own credential. For a repository of a *sensitive* category that is more than editing a
file: the ``templates`` repository holds TTP templates, and a TTP template is code that runs in the
``ttp-shim``. This policy keeps those edits with an administrator; reading stays ``git.files:read``.
"""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import MagicMock

import pytest
from sqlalchemy.orm import Session

from core.domain_exceptions import AccessDeniedError
from models.git_repositories import GitCategory
from services.git.write_policy import (
    SENSITIVE_WRITE_CATEGORIES,
    assert_may_write_repository,
    is_sensitive_repository,
)
from tests.unit._rbac_helpers import add_user, grant_role, override, rbac_session


@pytest.fixture
def db() -> Iterator[Session]:
    with rbac_session() as session:
        yield session


def _writer(db: Session):
    user = add_user(db, "writer")
    grant_role(db, user, "viewer")
    override(db, user, "git.files", "write", granted=True)
    return user


def _admin(db: Session):
    user = add_user(db, "root")
    grant_role(db, user, "admin")
    return user


def test_the_sensitive_categories_are_the_planned_ones() -> None:
    assert SENSITIVE_WRITE_CATEGORIES == {
        "templates",
        "agent",
        "workflow_steps",
        "workflows",
        "cicd_pipeline",
    }


def test_every_sensitive_category_is_a_real_category() -> None:
    assert SENSITIVE_WRITE_CATEGORIES <= {category.value for category in GitCategory}


@pytest.mark.parametrize("category", sorted(SENSITIVE_WRITE_CATEGORIES))
def test_a_non_admin_writer_may_not_write_a_sensitive_repository(
    db: Session, category: str
) -> None:
    user = _writer(db)
    with pytest.raises(AccessDeniedError) as caught:
        assert_may_write_repository(db, user.id, {"category": category, "name": "r"})
    assert category in caught.value.detail
    assert "administrator" in caught.value.detail


@pytest.mark.parametrize("category", sorted(SENSITIVE_WRITE_CATEGORIES))
def test_an_admin_may_write_it(db: Session, category: str) -> None:
    assert_may_write_repository(db, _admin(db).id, {"category": category, "name": "r"})


@pytest.mark.parametrize(
    "category", sorted({c.value for c in GitCategory} - SENSITIVE_WRITE_CATEGORIES)
)
def test_a_writer_may_write_every_other_category(db: Session, category: str) -> None:
    assert_may_write_repository(db, _writer(db).id, {"category": category, "name": "r"})


@pytest.mark.parametrize("category", [GitCategory.TEMPLATES, GitCategory.CONFIGS])
def test_the_category_may_be_an_enum_member(db: Session, category: GitCategory) -> None:
    repository = {"category": category}
    assert is_sensitive_repository(repository) == (category == GitCategory.TEMPLATES)


def test_a_repository_without_a_category_is_not_sensitive() -> None:
    assert not is_sensitive_repository({})
    assert not is_sensitive_repository({"category": None})


def test_the_category_is_compared_ignoring_case() -> None:
    assert is_sensitive_repository({"category": "Templates"})


def test_an_ordinary_repository_never_reads_the_roles() -> None:
    database = MagicMock()
    assert_may_write_repository(database, 1, {"category": "device_configs", "name": "r"})
    database.execute.assert_not_called()

"""An in-memory RBAC database for tests that need real role / override resolution.

``rbac_session()`` seeds the permission catalogue and the system roles (``admin``, ``viewer``), so
a test can give a user a role, or a per-user allow / deny override, and ask the real
``RBACService`` what that user holds.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import cast

from sqlalchemy import Table, create_engine
from sqlalchemy.orm import Session, sessionmaker

from core.models.rbac import Permission, Role, RolePermission, UserPermission, UserRole
from core.models.users import User
from services.auth.rbac_seed import seed_rbac

_MODELS = (User, Role, Permission, RolePermission, UserRole, UserPermission)


@contextmanager
def rbac_session(*extra_models: type) -> Iterator[Session]:
    """The RBAC tables, plus the tables of any ``extra_models`` (for example ``GitRepository``)."""
    engine = create_engine("sqlite:///:memory:")
    tables = [cast(Table, model.__table__) for model in (*_MODELS, *extra_models)]
    User.metadata.create_all(engine, tables=tables)
    session = sessionmaker(bind=engine)()
    seed_rbac(session)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def add_user(db: Session, name: str, *, active: bool = True) -> User:
    user = User(username=name, password_hash="hash", is_active=active)
    db.add(user)
    db.commit()
    return user


def grant_role(db: Session, user: User, role_name: str) -> None:
    role = db.query(Role).filter_by(name=role_name).one()
    db.add(UserRole(user_id=user.id, role_id=role.id))
    db.commit()


def override(db: Session, user: User, resource: str, action: str, *, granted: bool) -> None:
    """Allow or deny one permission for one user; calling it again changes the answer."""
    permission = db.query(Permission).filter_by(resource=resource, action=action).one()
    row = db.query(UserPermission).filter_by(user_id=user.id, permission_id=permission.id).first()
    if row is None:
        db.add(UserPermission(user_id=user.id, permission_id=permission.id, granted=granted))
    else:
        row.granted = granted
    db.commit()

"""Seed helpers — build the DB rows the API would create, idempotently.

Every helper is safe to call again on a test DB that was not dropped: it
removes any stale row with the same name/key first, then recreates it.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from core.domain_exceptions import ConflictError, NotFoundError
from models.settings import SettingCreate
from services.credentials.credentials_service import CredentialsService
from services.credentials.exceptions import CredentialNameConflictError, CredentialNotFoundError
from services.git.repository_service import GitRepositoryService
from services.settings.settings_service import SettingsService


def _seed_token_source(
    db: Session,
    *,
    source_type: str,
    source_id: str,
    url: str,
    token: str,
    verify_ssl: bool,
    credential_name: str,
    credential_username: str,
) -> str:
    """Create ``sources.<type>.<id>`` exactly the way the API does.

    Since the source-credential refactor, a ``sources.*`` setting references a global vault
    ``Credential`` by ``credential_id``; the inline ``token`` sent to
    ``SettingsService.create_setting`` is discarded (``_normalize_source_value``). So seed the
    global ``token`` credential first and store *its id* on the setting value, the shape
    ``get_source_config`` / ``resolve_global_secret`` read back. Returns the source id.
    """
    key = f"sources.{source_type}.{source_id}"
    service = SettingsService(db)
    # The source goes first: the credential-in-use guard refuses to delete a credential that a
    # source setting still references.
    try:
        service.delete_setting(key)
    except NotFoundError:
        pass

    _delete_credential_by_name(db, credential_name)
    credentials = CredentialsService(db)
    try:
        created = credentials.create_credential(
            name=credential_name,
            username=credential_username,
            cred_type="token",
            password=token,
            source="general",
            visibility="global",
        )
        credential_id = int(created["id"])
    except CredentialNameConflictError:
        credential_id = _credential_id_by_name(db, credential_name)

    try:
        service.create_setting(
            SettingCreate(
                key=key,
                value={"url": url, "verify_ssl": verify_ssl, "credential_id": credential_id},
                description=f"integration-test {source_type} source",
            )
        )
    except ConflictError:
        pass
    return source_id


def seed_nautobot_source(
    db: Session,
    *,
    source_id: str,
    url: str,
    token: str,
    verify_ssl: bool = False,
    credential_name: str = "itest-nautobot",
) -> str:
    return _seed_token_source(
        db,
        source_type="nautobot",
        source_id=source_id,
        url=url,
        token=token,
        verify_ssl=verify_ssl,
        credential_name=credential_name,
        credential_username="nautobot",
    )


def seed_mattermost_source(
    db: Session,
    *,
    source_id: str,
    url: str,
    token: str,
    verify_ssl: bool = True,
    credential_name: str = "itest-mattermost",
) -> str:
    return _seed_token_source(
        db,
        source_type="mattermost",
        source_id=source_id,
        url=url,
        token=token,
        verify_ssl=verify_ssl,
        credential_name=credential_name,
        credential_username="mattermost",
    )


def _delete_credential_by_name(db: Session, name: str) -> None:
    service = CredentialsService(db)
    for cred in service.list_credentials(
        include_expired=True, source="general", acting_user_id=None
    ):
        if cred["name"] == name:
            try:
                service.delete_credential(int(cred["id"]))
            except CredentialNotFoundError:
                pass


def _credential_id_by_name(db: Session, name: str) -> int:
    for cred in CredentialsService(db).list_credentials(
        include_expired=True, source="general", acting_user_id=None
    ):
        if cred["name"] == name:
            return int(cred["id"])
    raise NotFoundError(f"credential {name!r} not found after seeding")


def seed_ssh_credential(
    db: Session,
    *,
    name: str = "itest-ssh",
    username: str,
    password: str,
) -> str:
    """Create a global ``ssh`` credential usable by ``resolve_ssh_credential``.

    Returns the credential name (the value steps reference).
    """
    _delete_credential_by_name(db, name)
    try:
        CredentialsService(db).create_credential(
            name=name,
            username=username,
            cred_type="ssh",
            password=password,
            source="general",
            visibility="global",
        )
    except CredentialNameConflictError:
        pass
    return name


def seed_shared_secret(db: Session, *, name: str, passphrase: str) -> str:
    """Create a global ``shared_secret`` credential (what Encrypt/Decrypt Attribute use)."""
    _delete_credential_by_name(db, name)
    try:
        CredentialsService(db).create_credential(
            name=name,
            username="shared-secret",
            cred_type="shared_secret",
            password=passphrase,
            source="general",
            visibility="global",
        )
    except CredentialNameConflictError:
        pass
    return name


def seed_git_repository(
    db: Session,
    *,
    name: str = "itest",
    url: str,
    branch: str = "main",
    token: str,
    credential_name: str = "itest-git",
    category: str = "device_configs",
    verify_ssl: bool = False,
) -> dict[str, Any]:
    """Create a global ``token`` credential + a ``git_repositories`` row.

    Returns ``{"id": int, "repository": <_to_dict()>, "credential_name": str}``.
    """
    service = GitRepositoryService(db)
    existing = next(
        (r for r in service.get_repositories(active_only=False) if r["name"] == name),
        None,
    )
    # The repository goes first: the credential-in-use guard refuses to delete a credential
    # that a repository row still references.
    if existing is not None:
        service.delete_repository(int(existing["id"]), hard_delete=True)

    _delete_credential_by_name(db, credential_name)
    try:
        CredentialsService(db).create_credential(
            name=credential_name,
            username="git",
            cred_type="token",
            password=token,
            source="general",
            visibility="global",
        )
    except CredentialNameConflictError:
        pass

    repo_id = service.create_repository(
        {
            "name": name,
            "category": category,
            "url": url,
            "branch": branch,
            "auth_type": "token",
            "credential_name": credential_name,
            "verify_ssl": verify_ssl,
            "is_active": True,
        }
    )
    return {
        "id": repo_id,
        "repository": service.get_repository(repo_id),
        "credential_name": credential_name,
    }

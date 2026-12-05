"""DB-backed adapters for the workflow tools (references, validation, notes) and their contracts.

Tools run inside an async generator after the request's session was released, so each call opens
its own short-lived session in a worker thread and checks the calling user's RBAC itself.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any, Protocol

from core.database import SessionLocal
from core.domain_exceptions import AccessDeniedError, NotFoundError
from core.source_keys import SourceType, source_key_prefix
from models.plugins import PluginDefinition
from repositories.inventory_repository import InventoryRepository
from repositories.settings_repository import SettingsRepository
from services.auth.rbac_service import RBACService
from services.credentials.credentials_service import CredentialsService
from services.git.repository_service import GitRepositoryService
from services.plugin_registry.plugin_registry_service import PluginRegistryService
from services.workflow.workflow_service import WorkflowService
from services.workflow.workflow_validation_service import WorkflowValidationService

SOURCE_TYPES: tuple[SourceType, ...] = (
    "nautobot",
    "ise",
    "pyats",
    "mattermost",
    "batfish",
    "catalyst_center",
)


class ReferencePermissionError(Exception):
    """The calling user may not list this kind of reference."""


class ValidationOutcome(Protocol):
    findings: Sequence[Any]


class PluginCatalogue(Protocol):
    def list_plugins(self, include_disabled: bool = False) -> list[PluginDefinition]: ...

    def get_plugin(
        self, plugin_id: str, include_disabled: bool = False
    ) -> PluginDefinition | None: ...

    def get_plugin_config(self, plugin_id: str) -> dict[str, Any] | None: ...


class ReferenceReader(Protocol):
    async def list_references(self, kind: str) -> list[dict[str, Any]]: ...


class WorkflowValidator(Protocol):
    async def validate(
        self, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
    ) -> ValidationOutcome: ...


class DbReferenceReader:
    """Lists what the user could pick in the builder: ids and names only, never secrets."""

    def __init__(self, user_id: int, username: str) -> None:
        self._user_id = user_id
        self._username = username

    async def list_references(self, kind: str) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._list, kind)

    def _list(self, kind: str) -> list[dict[str, Any]]:
        with SessionLocal() as db:
            rbac = RBACService(db)

            def require(resource: str) -> None:
                if not rbac.has_permission(self._user_id, resource, "read"):
                    raise ReferencePermissionError

            if kind == "credentials":
                require("credentials")
                rows = CredentialsService(db).list_credentials(
                    include_expired=False, source="general", acting_user_id=self._user_id
                )
                return [{"id": r["id"], "name": r["name"], "type": r["type"]} for r in rows]
            if kind == "git_repositories":
                require("git.repositories")
                rows = GitRepositoryService(db).get_repositories(active_only=True)
                return [
                    {"id": r["id"], "name": r["name"], "category": r.get("category")} for r in rows
                ]
            if kind == "inventories":
                require("sources.nautobot")
                inventories = InventoryRepository(db).list_inventories(username=self._username)
                return [
                    {"id": i.id, "name": i.name, "scope": i.scope, "type": i.inventory_type}
                    for i in inventories
                ]
            if kind == "sources":
                settings_repo = SettingsRepository(db)
                found: list[dict[str, Any]] = []
                for source_type in SOURCE_TYPES:
                    if not rbac.has_permission(self._user_id, f"sources.{source_type}", "read"):
                        continue
                    prefix = source_key_prefix(source_type)
                    found.extend(
                        {"type": source_type, "id": row.key.removeprefix(prefix)}
                        for row in settings_repo.list_all(key_prefix=prefix)
                    )
                return found
            return []


class DbWorkflowValidator:
    """Runs the four validation tiers as the calling user (credential visibility is per user)."""

    def __init__(self, user_id: int, registry: PluginRegistryService) -> None:
        self._user_id = user_id
        self._registry = registry

    async def validate(self, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> Any:
        return await asyncio.to_thread(self._run, nodes, edges)

    def _run(self, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> Any:
        with SessionLocal() as db:
            return WorkflowValidationService(db, self._registry).validate(
                nodes, edges, acting_user_id=self._user_id
            )


class NotesReader(Protocol):
    async def read_notes(self, workflow_id: int) -> str | None: ...


class DbWorkflowNotesReader:
    """Reads the saved wiki notes of a workflow as the calling user.

    ``None`` means "the user may not read this workflow's wiki" (unknown id, a private workflow of
    someone else, no ``workflows:read``). A readable workflow without notes gives ``""``, so a
    missing wiki is never mistaken for a missing permission.
    """

    def __init__(self, user_id: int) -> None:
        self._user_id = user_id

    async def read_notes(self, workflow_id: int) -> str | None:
        return await asyncio.to_thread(self.read_notes_sync, workflow_id)

    def read_notes_sync(self, workflow_id: int) -> str | None:
        with SessionLocal() as db:
            if not RBACService(db).has_permission(self._user_id, "workflows", "read"):
                return None
            try:
                return WorkflowService(db).get_notes(workflow_id, self._user_id) or ""
            except NotFoundError, AccessDeniedError:
                return None

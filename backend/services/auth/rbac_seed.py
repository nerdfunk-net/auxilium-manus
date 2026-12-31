from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass

from pwdlib import PasswordHash
from sqlalchemy.orm import Session

from core.models.users import User
from repositories.rbac_repository import RBACRepository
from repositories.user_repository import UserRepository

logger = logging.getLogger(__name__)

_password_hash = PasswordHash.recommended()

AI_ASSISTANT_USERNAME = "ai-assistant"

DEFAULT_PERMISSIONS: list[tuple[str, str, str]] = [
    ("client_data", "read", "View collected client data: where MAC and IP addresses were seen"),
    ("reports", "read", "Query report data and view reports"),
    ("reports", "write", "Create and edit reports"),
    ("reports", "delete", "Delete reports and report snapshots"),
    ("reports", "send", "Send report snapshots by email (PDF download needs only reports:read)"),
    ("git.repositories", "read", "View git repository configurations"),
    ("git.repositories", "write", "Create or update git repository configurations"),
    ("git.repositories", "delete", "Delete git repository configurations"),
    ("git.operations", "execute", "Sync (clone/pull/push) git repositories"),
    ("git.files", "read", "Browse files inside a git repository"),
    ("git.files", "write", "Edit a file in a git repository (commits and pushes)"),
    ("git.debug", "read", "View git repository diagnostics"),
    ("git.debug", "execute", "Run git debug probes (read/write/delete/push)"),
    ("sources.nautobot", "read", "View Nautobot-backed inventory sources"),
    ("sources.nautobot", "write", "Create or update Nautobot-backed inventory sources"),
    ("sources.nautobot", "delete", "Delete Nautobot-backed inventory sources"),
    ("sources.ise", "read", "View Cisco ISE sources and network devices"),
    ("sources.ise", "write", "Create or update Cisco ISE sources and network devices"),
    ("sources.ise", "delete", "Delete Cisco ISE sources and network devices"),
    ("sources.catalyst_center", "read", "View Cisco Catalyst Center sources"),
    ("sources.catalyst_center", "write", "Create or update Cisco Catalyst Center sources"),
    ("sources.catalyst_center", "delete", "Delete Cisco Catalyst Center sources"),
    ("sources.aci", "read", "View Cisco ACI (APIC) sources and fabric switches"),
    ("sources.aci", "write", "Create or update Cisco ACI (APIC) sources"),
    ("sources.aci", "delete", "Delete Cisco ACI (APIC) sources"),
    ("sources.pyats", "read", "View pyATS shim sources"),
    ("sources.pyats", "write", "Create or update pyATS shim sources"),
    ("sources.pyats", "delete", "Delete pyATS shim sources"),
    ("sources.ttp", "read", "View TTP shim sources and TTP template names"),
    ("sources.ttp", "write", "Create or update TTP shim sources"),
    ("sources.ttp", "delete", "Delete TTP shim sources"),
    ("sources.batfish", "read", "View Batfish sources and list networks/snapshots"),
    ("sources.batfish", "write", "Create or update Batfish sources"),
    ("sources.batfish", "delete", "Delete Batfish sources"),
    # Ad-hoc questions from the Template Editor return routing tables, ACL
    # verdicts, and extracted facts for ANY network on the coordinator --
    # including networks built by workflows the caller cannot see (B2).
    # Deliberately not a "read" action, so the seeded viewer role never gets it.
    ("sources.batfish", "query", "Run ad-hoc Batfish questions from the template editor"),
    ("sources.agent", "read", "View agent sources (transport and identity; never the secret)"),
    ("sources.agent", "write", "Create or update agent sources"),
    ("sources.agent", "delete", "Delete agent sources"),
    ("sources.mattermost", "read", "View Mattermost sources"),
    ("sources.mattermost", "write", "Create or update Mattermost sources"),
    ("sources.mattermost", "delete", "Delete Mattermost sources"),
    ("secret_manager.connections", "read", "View secret manager connection configurations"),
    (
        "secret_manager.connections",
        "write",
        "Create or update secret manager connection configurations",
    ),
    ("secret_manager.connections", "delete", "Delete secret manager connection configurations"),
    ("workflow_steps", "read", "View available workflow step plugins and configs"),
    ("topology_maps", "read", "Open saved topology maps"),
    ("topology_maps", "write", "Save topology maps"),
    ("topology_maps", "delete", "Delete saved topology maps"),
    ("workflows", "read", "View workflow definitions"),
    ("workflows", "write", "Create or update workflow definitions"),
    ("workflows", "delete", "Delete workflow definitions"),
    ("workflows", "execute", "Trigger, cancel, or step a workflow run"),
    ("workflows", "publish", "Publish or unpublish a workflow to the background execution tier"),
    (
        "workflows",
        "release_ai",
        "Release a workflow so the Ask the Net assistant can propose running it",
    ),
    ("workflow_runs", "read", "View workflow run history, logs, and artifacts"),
    ("workflow_runs", "delete", "Delete workflow run history"),
    ("change_requests", "read", "View change requests and rendered-config diffs"),
    ("change_requests", "approve", "Approve, deploy, or reject a change request"),
    ("netmiko", "execute", "Run commands against network devices via Netmiko"),
    ("credentials", "read", "View credential metadata"),
    ("credentials", "write", "Create or update credentials"),
    ("credentials", "delete", "Delete credentials"),
    ("credentials", "reveal", "View decrypted credential secrets"),
    ("templates", "read", "View and render command/config templates"),
    ("templates", "write", "Create or update templates"),
    ("templates", "delete", "Delete templates"),
    ("settings", "read", "View application settings"),
    ("settings", "write", "Create or update application settings"),
    ("hatchet_settings", "read", "View Hatchet workflow engine settings"),
    ("cache_settings", "read", "View cache/Redis settings and stats"),
    ("cache_settings", "write", "Update or clear cache/Redis settings"),
    ("logging_settings", "read", "View application logging configuration"),
    ("logging_settings", "write", "Update application logging configuration"),
    ("general_settings", "read", "View application general configuration"),
    ("general_settings", "write", "Update application general configuration"),
    ("rbac.permissions", "read", "View the permission catalog"),
    ("rbac.permissions", "write", "Create permissions"),
    ("rbac.permissions", "delete", "Delete permissions"),
    ("rbac.roles", "read", "View roles and their permissions"),
    ("rbac.roles", "write", "Create or update roles and role-permission assignments"),
    ("rbac.roles", "delete", "Delete roles"),
    ("users", "read", "View user accounts and their roles"),
    ("users", "write", "Create or update user accounts, roles, and permission overrides"),
    ("users", "delete", "Delete user accounts"),
    ("system.database", "read", "View database schema sync status"),
    ("system.database", "write", "Apply database schema migrations"),
    ("system.rbac", "write", "Re-seed or reset the RBAC permission/role catalog"),
    ("system.certificates", "read", "View CA certificate files and system trust status"),
    ("system.certificates", "write", "Upload, install, or remove CA certificate files"),
    ("system.oidc", "read", "View OIDC provider configuration and debug status"),
    ("system.mail", "read", "View the mail (SMTP) server settings"),
    ("system.mail", "write", "Change the mail (SMTP) server settings and test the connection"),
    # Capabilities a workflow step uses. Each step declares what it needs in registry.yaml
    # (``required_permissions``) and the run's acting user must hold it when the run starts, when
    # a schedule fires and before the step executes (doc/plans/ENFORCE_RBAC.md). No seeded role
    # but admin holds them: grant them to a custom role deliberately.
    ("nautobot.data", "write", "Workflow steps that create or update Nautobot objects"),
    ("nautobot.data", "delete", "Workflow steps that delete Nautobot objects"),
    ("nautobot.jobs", "execute", "Workflow steps that start a Nautobot Job"),
    ("sources.ise", "reveal_secret", "Workflow steps that read a TACACS+ key from ISE"),
    (
        "sources.catalyst_center",
        "execute",
        "Workflow steps that run CLI commands on devices through Catalyst Center",
    ),
    ("sources.pyats", "execute", "Workflow steps that log into devices through the pyATS shim"),
    ("devices.config", "replace", "Workflow steps that replace a device configuration"),
    ("client_data", "write", "Workflow steps that store collected client data"),
    ("device_data", "read", "Workflow steps that read stored device data records"),
    ("device_data", "write", "Workflow steps that store device data records"),
    (
        "secret_manager.secrets",
        "read",
        "Workflow steps that read a secret value from a Secret Manager",
    ),
    (
        "secret_manager.secrets",
        "write",
        "Workflow steps that write or generate a secret value in a Secret Manager",
    ),
    ("webhooks", "send", "Workflow steps that call an outbound webhook URL"),
    ("mail", "send", "Workflow steps that send email through the configured mail server"),
    ("change_requests", "create", "Workflow steps that open a change request"),
    ("export_files", "read", "Workflow steps that read files from the export directory"),
    ("export_files", "write", "Workflow steps that write files to the export directory"),
    # Switch for the in-app AI assistant. Additive: every tool the assistant calls still
    # enforces the underlying resource permission (doc/ai_integration/AI_ASSISTANT.md §8).
    ("ai_assistant", "use", "Use the in-app AI assistant (also requires the user to enable it)"),
]

SYSTEM_ROLES: dict[str, str] = {
    "admin": "Full access to every resource and action",
    "viewer": (
        "Read access to workflows, runs, inventory, change requests, reports, templates "
        "and repository files"
    ),
    "ai-assistant": "Restricted role for the AI workflow-building assistant",
}

# What a newly approved SSO user may see (S2-06). No administrative reads, no credential names,
# no settings, no users/roles, no source or repository configuration, no diagnostics. The seed owns
# this role: it re-asserts exactly this set at every start, so operators who need more create a
# custom role.
VIEWER_PERMISSIONS: frozenset[tuple[str, str]] = frozenset(
    {
        ("workflows", "read"),
        ("topology_maps", "read"),
        ("workflow_runs", "read"),
        ("sources.nautobot", "read"),
        ("change_requests", "read"),
        ("reports", "read"),
        ("templates", "read"),
        ("workflow_steps", "read"),
        ("git.files", "read"),
    }
)

# Curated allowlist, not derived from DEFAULT_PERMISSIONS like admin ("everything")
# or viewer ("every read") — this role must never gain workflows:execute/publish/
# delete, change_requests:approve, credentials:reveal, or anything under
# rbac.*/users/system.*/secret_manager.* (see doc/ai_collaboration/PROCESS.md).
AI_ASSISTANT_PERMISSIONS: list[tuple[str, str]] = [
    ("workflows", "read"),
    ("workflows", "write"),
    ("credentials", "read"),
    ("git.repositories", "read"),
    ("sources.nautobot", "read"),
    ("sources.mattermost", "read"),
    ("sources.batfish", "read"),
    ("sources.pyats", "read"),
    ("sources.ttp", "read"),
    ("templates", "read"),
    ("templates", "write"),
    # No templates:delete -- ai_template_apply.py never exposes a delete verb;
    # AI drafts/edits templates but a human must remove one, same convention
    # as workflows:write without workflows:delete above.
]


def seed_rbac(db: Session) -> None:
    """Idempotently create the default permission catalog and system roles."""
    repo = RBACRepository(db)

    for resource, action, description in DEFAULT_PERMISSIONS:
        if repo.get_permission(resource, action) is None:
            repo.create_permission(resource, action, description)

    for role_name, role_description in SYSTEM_ROLES.items():
        if repo.get_role_by_name(role_name) is None:
            repo.create_role(role_name, description=role_description, is_system=True)

    admin_role = repo.get_role_by_name("admin")
    viewer_role = repo.get_role_by_name("viewer")

    for resource, action, _ in DEFAULT_PERMISSIONS:
        permission = repo.get_permission(resource, action)
        if permission is None:
            continue

        if admin_role is not None:
            repo.assign_permission_to_role(admin_role.id, permission.id, granted=True)


    if viewer_role is not None:
        for resource, action in VIEWER_PERMISSIONS:
            permission = repo.get_permission(resource, action)
            if permission is not None:
                repo.assign_permission_to_role(viewer_role.id, permission.id, granted=True)
        for permission in repo.get_role_permissions(viewer_role.id):
            if (permission.resource, permission.action) not in VIEWER_PERMISSIONS:
                repo.remove_permission_from_role(viewer_role.id, permission.id)

    ai_assistant_role = repo.get_role_by_name("ai-assistant")
    if ai_assistant_role is not None:
        for resource, action in AI_ASSISTANT_PERMISSIONS:
            permission = repo.get_permission(resource, action)
            if permission is not None:
                repo.assign_permission_to_role(ai_assistant_role.id, permission.id, granted=True)

    logger.info(
        "RBAC seed complete: %s permissions, %s system roles",
        len(DEFAULT_PERMISSIONS),
        len(SYSTEM_ROLES),
    )


def ensure_ai_assistant_user(db: Session) -> User:
    """Idempotently seed the restricted `ai-assistant` service account.

    Created inactive: this account never logs in interactively (its password is
    random and discarded), and `is_active=False` is the global kill-switch an admin
    must flip on in Settings -> Users before backend/scripts/ai_workflow_apply.py
    will do anything — see doc/ai_collaboration/PROCESS.md. Callers pass their own
    UserRepository to keep this in the caller's transaction (mirrors
    AuthService.ensure_initial_admin's get-or-create idiom).
    """
    users = UserRepository(db)
    existing_user = users.get_by_username(AI_ASSISTANT_USERNAME)
    if existing_user is not None:
        return existing_user

    return users.create_user(
        username=AI_ASSISTANT_USERNAME,
        password_hash=_password_hash.hash(secrets.token_urlsafe(32)),
        is_active=False,
    )


def remove_all_rbac_data(db: Session) -> None:
    """Delete every role and permission. FK cascades clear role/user assignments."""
    repo = RBACRepository(db)

    for role in repo.list_roles():
        repo.delete_role(role.id)

    for permission in repo.list_permissions():
        repo.delete_permission(permission.id)

    logger.warning("RBAC data removed: all roles and permissions deleted")


@dataclass(frozen=True)
class RbacSeedResult:
    permissions_seeded: int
    roles_seeded: int
    removed_existing: bool


def admin_reseed_rbac(db: Session, *, remove_existing: bool = False) -> RbacSeedResult:
    """Re-seed the RBAC catalog, optionally wiping it first.

    A full wipe cascades-deletes user_roles, which would strip the calling
    admin's own role until the next app restart — so this re-runs the same
    admin-role-assignment step main.py's lifespan performs on every boot.
    """
    if remove_existing:
        remove_all_rbac_data(db)

    seed_rbac(db)

    from services.auth.auth_service import AuthService
    from services.auth.rbac_service import RBACService

    admin_user = AuthService(db).ensure_initial_admin()
    rbac = RBACService(db)
    # After a wipe nobody holds any role, so this still re-grants (intended —
    # remove_all_rbac_data cascaded user_roles). Without a wipe, respect a
    # deliberate demotion exactly as main.py's lifespan does (S10).
    if admin_user is not None and not rbac.role_has_members("admin"):
        rbac.assign_role_to_user_by_name(admin_user.id, "admin")

    repo = RBACRepository(db)
    return RbacSeedResult(
        permissions_seeded=len(repo.list_permissions()),
        roles_seeded=len(repo.list_roles()),
        removed_existing=remove_existing,
    )

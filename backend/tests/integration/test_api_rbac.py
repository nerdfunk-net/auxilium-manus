"""Authorization through the real API: who may call what (roles, overrides, delegation rules).

``viewer`` is the seeded read-only role, ``admin`` holds everything. The matrix pins what the
docs promise (``doc/claude/auth.md``): a viewer reads workflows, templates, reports and the
Nautobot inventory, and nothing that writes or administers.
"""

from __future__ import annotations

import pytest

from tests.integration.helpers.api import API, bearer, lab_user, token_of

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("require_postgres")]

# (method, path, anonymous, viewer, admin). The admin answers 422 / 404 where the request is
# deliberately empty or names nothing: the permission check comes first, so the viewer's 403
# proves the gate and the admin's answer proves it let the request through.
MATRIX = [
    ("GET", "/workflows", 401, 200, 200),
    ("GET", "/workflows/gallery", 401, 200, 200),
    ("GET", "/templates", 401, 200, 200),
    ("GET", "/reports/definitions", 401, 200, 200),
    ("GET", "/sources/nautobot/configured-sources", 401, 200, 200),
    ("GET", "/users", 401, 403, 200),
    ("GET", "/credentials", 401, 403, 200),
    ("GET", "/settings", 401, 403, 200),
    ("GET", "/rbac/roles", 401, 403, 200),
    ("POST", "/workflows", 401, 403, 422),
    ("POST", "/workflows/999999/runs", 401, 403, 404),
    ("DELETE", "/workflows/999999", 401, 403, 404),
    ("POST", "/users", 401, 403, 422),
]


@pytest.mark.parametrize(("method", "path", "anonymous", "viewer", "admin"), MATRIX)
def test_who_may_call_what(api_client, method, path, anonymous, viewer, admin) -> None:
    body = {} if method == "POST" else None
    with lab_user("viewer") as v, lab_user("admin") as a:
        answers = {
            "anonymous": api_client.request(method, f"{API}{path}", json=body).status_code,
            "viewer": api_client.request(
                method, f"{API}{path}", json=body, headers=bearer(token_of(api_client, v))
            ).status_code,
            "admin": api_client.request(
                method, f"{API}{path}", json=body, headers=bearer(token_of(api_client, a))
            ).status_code,
        }

    assert answers == {"anonymous": anonymous, "viewer": viewer, "admin": admin}


def _role_id(client, token: str, name: str) -> int:
    roles = client.get(f"{API}/rbac/roles", headers=bearer(token)).json()
    return next(r["id"] for r in roles if r["name"] == name)


def _permission_id(client, token: str, resource: str, action: str) -> int:
    rows = client.get(f"{API}/rbac/permissions", headers=bearer(token)).json()
    return next(p["id"] for p in rows if p["resource"] == resource and p["action"] == action)


def test_an_admin_cannot_change_their_own_roles(api_client) -> None:
    """P1: nobody edits their own roles, administrators included."""
    with lab_user("admin") as admin:
        token = token_of(api_client, admin)
        viewer_role = _role_id(api_client, token, "viewer")

        response = api_client.post(
            f"{API}/rbac/users/{admin.id}/roles",
            headers=bearer(token),
            json={"user_id": admin.id, "role_id": viewer_role},
        )

        assert response.status_code == 403
        roles = api_client.get(f"{API}/rbac/users/{admin.id}/roles", headers=bearer(token))
        assert "admin" in roles.json(), "the refused change did not happen"


def test_a_viewer_cannot_make_themselves_admin(api_client) -> None:
    with lab_user("viewer") as viewer, lab_user("admin") as admin:
        admin_token = token_of(api_client, admin)
        admin_role = _role_id(api_client, admin_token, "admin")

        response = api_client.post(
            f"{API}/rbac/users/{viewer.id}/roles",
            headers=bearer(token_of(api_client, viewer)),
            json={"user_id": viewer.id, "role_id": admin_role},
        )

        assert response.status_code == 403
        roles = api_client.get(f"{API}/rbac/users/{viewer.id}/roles", headers=bearer(admin_token))
        assert roles.json() == ["viewer"]


def test_a_deny_override_beats_the_role_and_a_removed_override_restores_it(api_client) -> None:
    """Precedence: user override (allow or deny) > role grant > default deny."""
    with lab_user("viewer") as viewer, lab_user("admin") as admin:
        admin_token = token_of(api_client, admin)
        viewer_token = token_of(api_client, viewer)
        read_workflows = _permission_id(api_client, admin_token, "workflows", "read")
        assert api_client.get(f"{API}/workflows", headers=bearer(viewer_token)).status_code == 200

        denied = api_client.post(
            f"{API}/rbac/users/{viewer.id}/permissions",
            headers=bearer(admin_token),
            json={"user_id": viewer.id, "permission_id": read_workflows, "granted": False},
        )
        assert denied.status_code == 204
        # Permissions are read from the database on every request: no token refresh needed.
        assert api_client.get(f"{API}/workflows", headers=bearer(viewer_token)).status_code == 403

        removed = api_client.delete(
            f"{API}/rbac/users/{viewer.id}/permissions/{read_workflows}",
            headers=bearer(admin_token),
        )
        assert removed.status_code == 204
        assert api_client.get(f"{API}/workflows", headers=bearer(viewer_token)).status_code == 200


def test_a_viewer_cannot_delete_an_admin(api_client) -> None:
    """The users routes are closed to a viewer."""
    with lab_user("viewer") as viewer, lab_user("admin") as admin:
        token = token_of(api_client, viewer)

        deleted = api_client.delete(f"{API}/users/{admin.id}", headers=bearer(token))

        assert deleted.status_code == 403
        assert token_of(api_client, admin), "the admin can still log in"

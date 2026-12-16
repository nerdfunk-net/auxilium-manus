"""Authentication through the real API: login, tokens, forced password change, logout, refresh.

The app runs in-process on the test database (``api_client``). Every test makes its own user, so
one test revoking or changing a user never affects another.
"""

from __future__ import annotations

import pytest

from tests.integration.helpers.api import API, bearer, lab_user, login, token_of

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("require_postgres")]

NEW_PASSWORD = "Itest-NewPassw0rd-9x!"


def test_login_returns_a_token_that_identifies_the_user(api_client) -> None:
    with lab_user("viewer") as user:
        response = login(api_client, user)

        assert response.status_code == 200
        body = response.json()
        assert body["token_type"].lower() == "bearer"
        assert body["expires_in"] > 0
        me = api_client.get(f"{API}/auth/me", headers=bearer(body["access_token"]))
        assert me.status_code == 200
        assert me.json()["username"] == user.username


def test_wrong_password_and_unknown_user_look_the_same(api_client) -> None:
    with lab_user("viewer") as user:
        wrong = login(api_client, user, password="Wrong-Passw0rd-123")
    unknown = api_client.post(
        f"{API}/auth/login", json={"username": "itest-no-such-user", "password": "x" * 14}
    )

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json(), "the answer must not reveal which usernames exist"


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer not-a-token"}], ids=["none", "junk"]
)
def test_protected_route_refuses_missing_and_invalid_tokens(api_client, headers) -> None:
    assert api_client.get(f"{API}/auth/me", headers=headers).status_code == 401
    assert api_client.get(f"{API}/workflows", headers=headers).status_code == 401


def test_inactive_user_cannot_log_in(api_client) -> None:
    import core.database as db_mod
    from services.users.user_service import UserService

    with lab_user("viewer") as user:
        with db_mod.SessionLocal() as db:
            UserService(db).set_active(user.id, False, actor_user_id=None)

        assert login(api_client, user).status_code == 401


def test_forced_password_change_blocks_everything_else_until_done(api_client) -> None:
    with lab_user("viewer", must_change_password=True) as user:
        token = token_of(api_client, user)

        blocked = api_client.get(f"{API}/workflows", headers=bearer(token))
        assert blocked.status_code == 403
        assert blocked.json()["detail"]["code"] == "password_change_required"
        assert api_client.get(f"{API}/auth/me", headers=bearer(token)).status_code == 200

        weak = api_client.post(
            f"{API}/auth/change-password",
            headers=bearer(token),
            json={"current_password": user.password, "new_password": "short"},
        )
        assert weak.status_code in {400, 422}

        changed = api_client.post(
            f"{API}/auth/change-password",
            headers=bearer(token),
            json={"current_password": user.password, "new_password": NEW_PASSWORD},
        )
        assert changed.status_code == 200
        fresh = changed.json()["access_token"]

        assert api_client.get(f"{API}/workflows", headers=bearer(fresh)).status_code == 200
        assert api_client.get(f"{API}/workflows", headers=bearer(token)).status_code == 401, (
            "the token from before the change is revoked"
        )
        assert login(api_client, user).status_code == 401, "the old password no longer works"
        assert login(api_client, user, password=NEW_PASSWORD).status_code == 200


def test_logout_revokes_every_token_of_the_user(api_client) -> None:
    with lab_user("viewer") as user:
        first, second = token_of(api_client, user), token_of(api_client, user)
        assert api_client.get(f"{API}/auth/me", headers=bearer(second)).status_code == 200

        assert api_client.post(f"{API}/auth/logout", headers=bearer(first)).status_code == 204

        assert api_client.get(f"{API}/auth/me", headers=bearer(first)).status_code == 401
        assert api_client.get(f"{API}/auth/me", headers=bearer(second)).status_code == 401, (
            "logout is global: it ends every session of the user"
        )
        assert token_of(api_client, user), "logging in again works"


def test_refresh_issues_a_working_session(api_client) -> None:
    with lab_user("viewer") as user:
        token = token_of(api_client, user)

        refreshed = api_client.post(f"{API}/auth/refresh", headers=bearer(token))

        assert refreshed.status_code == 200
        new_token = refreshed.json()["access_token"]
        assert refreshed.json()["user"]["username"] == user.username
        assert api_client.get(f"{API}/workflows", headers=bearer(new_token)).status_code == 200

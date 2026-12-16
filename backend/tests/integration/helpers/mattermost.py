"""Talk to the lab Mattermost directly (login, read a channel), outside the app.

The app's notify steps post with a bearer token. The tests get one by logging in with the lab
user, so no long-lived token is stored anywhere; the session token lives as long as the test
session. Reading the channel back is how a test proves that a step really posted.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from tests.integration.helpers import env as env_helpers

TIMEOUT_SECONDS = 20.0


@dataclass(frozen=True)
class MattermostSession:
    base_url: str
    token: str
    team: str
    channel: str

    def _get(self, path: str) -> Any:
        response = httpx.get(
            f"{self.base_url}/api/v4{path}",
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        return response.json()

    def channel_id(self) -> str:
        return self._get(f"/teams/name/{self.team}/channels/name/{self.channel}")["id"]

    def posts_since(self, since_ms: int) -> list[str]:
        """Messages posted to the test channel at or after ``since_ms`` (epoch milliseconds)."""
        data = self._get(f"/channels/{self.channel_id()}/posts?since={since_ms}")
        return [p["message"] for p in data["posts"].values() if p["create_at"] >= since_ms]


def now_ms() -> int:
    return int(time.time() * 1000)


def login() -> MattermostSession:
    cfg = env_helpers.mattermost()
    response = httpx.post(
        f"{cfg.url}/api/v4/users/login",
        json={"login_id": cfg.username, "password": cfg.password},
        timeout=TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return MattermostSession(
        base_url=cfg.url, token=response.headers["Token"], team=cfg.team, channel=cfg.channel
    )

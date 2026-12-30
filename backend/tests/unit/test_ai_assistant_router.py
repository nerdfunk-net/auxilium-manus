"""TestClient tests for /ai/*: enable switch enforced server-side, key write-only, SSE framing."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import MagicMock

import pytest
from _ai_helpers import FakeRepo
from _auth_helpers import make_auth_db, token_payload
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from core.auth import get_current_user, verify_token
from core.config import settings
from core.crypto import EncryptionService
from core.database import get_db
from core.models.users import User
from repositories.plugin_repository import PluginRepository
from routers.ai_assistant import chat as chat_routes
from routers.ai_assistant import deps as ai_deps
from routers.ai_assistant import exec_routes, router, settings_routes
from routers.ai_assistant import results as results_routes
from routers.ai_assistant.deps import get_ai_settings_service
from services.ai_assistant import general_capabilities
from services.ai_assistant.chat_service import ChatEvent
from services.ai_assistant.data_sharing import DataClass
from services.ai_assistant.run_reader import DbRunReader, RunAccessError
from services.ai_assistant.settings_service import AiSettingsService
from services.auth.rbac_service import RBACService
from services.plugin_registry.plugin_registry_service import PluginRegistryService

SECRET = "sk-ant-router-secret"


def _user(user_id: int = 1) -> User:
    user = User(username="tester", password_hash="hash", is_active=True)
    user.id = user_id
    return user


SESSIONS: list[MagicMock] = []


def _override_db() -> Iterator[MagicMock]:
    db = make_auth_db()
    SESSIONS.append(db)
    yield db


@pytest.fixture(autouse=True)
def _reset_sessions() -> None:
    SESSIONS.clear()


@pytest.fixture
def repo() -> FakeRepo:
    return FakeRepo()


@pytest.fixture
def allowed(monkeypatch: pytest.MonkeyPatch) -> dict[str, bool]:
    state = {"value": True}
    monkeypatch.setattr(RBACService, "has_permission", lambda self, *_a, **_k: state["value"])
    return state


@pytest.fixture
def client(repo: FakeRepo, allowed: dict[str, bool]) -> TestClient:
    service = AiSettingsService(repo, EncryptionService("test-secret-key-for-ai-router-0000"))
    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.dependency_overrides[verify_token] = lambda: token_payload()
    app.dependency_overrides[get_current_user] = lambda: _user(1)
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_ai_settings_service] = lambda: service
    return TestClient(app)


def _configure(client: TestClient, *, enabled: bool = True) -> None:
    response = client.patch("/api/ai/settings", json={"api_key": SECRET, "enabled": enabled})
    assert response.status_code == 200, response.text


def test_status_reports_each_reason(client: TestClient, allowed: dict[str, bool]) -> None:
    allowed["value"] = False
    assert client.get("/api/ai/status").json() == {"available": False, "reason": "no_permission"}

    allowed["value"] = True
    assert client.get("/api/ai/status").json()["reason"] == "disabled"

    client.patch("/api/ai/settings", json={"enabled": True})
    assert client.get("/api/ai/status").json()["reason"] == "not_configured"

    client.patch("/api/ai/settings", json={"api_key": SECRET})
    assert client.get("/api/ai/status").json() == {"available": True, "reason": "ok"}


def test_settings_require_permission(client: TestClient, allowed: dict[str, bool]) -> None:
    allowed["value"] = False

    assert client.get("/api/ai/settings").status_code == 403
    assert client.patch("/api/ai/settings", json={"enabled": True}).status_code == 403


def test_key_is_never_returned(client: TestClient) -> None:
    patched = client.patch("/api/ai/settings", json={"api_key": SECRET})
    fetched = client.get("/api/ai/settings")

    for response in (patched, fetched):
        assert SECRET not in response.text
        assert response.json()["api_key_set"] is True


def test_custom_base_url_requires_admin(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = {"provider": "openai_compat", "model": "m", "base_url": "http://10.0.0.5:11434/v1"}
    monkeypatch.setattr(RBACService, "has_role", lambda self, *_a, **_k: False)

    denied = client.patch("/api/ai/settings", json=body)

    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "ai_base_url_admin_only"
    # Everything else stays available to a plain user.
    assert client.patch("/api/ai/settings", json={"enabled": True}).status_code == 200


def test_unknown_fields_and_unavailable_provider_are_rejected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RBACService, "has_role", lambda self, *_a, **_k: True)
    assert client.patch("/api/ai/settings", json={"surprise": 1}).status_code == 422
    assert client.patch("/api/ai/settings", json={"provider": "nonsense"}).status_code == 422
    rejected = client.patch(
        "/api/ai/settings",
        json={"provider": "openai_compat", "base_url": "http://169.254.169.254/v1"},
    )
    assert rejected.status_code == 422
    assert rejected.json()["detail"]["code"] == "ai_settings_invalid"


def test_chat_is_refused_server_side_when_disabled(client: TestClient) -> None:
    _configure(client, enabled=False)

    response = client.post("/api/ai/chat", json={"messages": [{"role": "user", "content": "hi"}]})

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "ai_assistant_disabled"


def test_chat_streams_sse_events(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _configure(client)
    seen: dict[str, object] = {}

    async def fake_stream(config, messages, **kwargs):
        seen["model"] = config.model
        seen["messages"] = [(m.role, m.content) for m in messages]
        yield ChatEvent("text", {"text": "Hello"})
        yield ChatEvent("done", {})

    monkeypatch.setattr(chat_routes, "stream_chat", fake_stream)

    response = client.post("/api/ai/chat", json={"messages": [{"role": "user", "content": "hi"}]})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.text == ('event: text\ndata: {"text": "Hello"}\n\nevent: done\ndata: {}\n\n')
    assert seen["messages"] == [("user", "hi")]
    assert SECRET not in response.text


# AT3-02 / D3: the client re-sends the history each turn. It reaches the provider redacted with
# the request's Redactor, like a saved conversation, so a secret pasted earlier, or quoted in an
# earlier answer while content was shared, is not sent again as is.
def test_chat_history_is_redacted_before_it_reaches_the_provider(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(client)
    seen: dict[str, object] = {}

    async def fake_stream(config, messages, **kwargs):
        seen["messages"] = [(m.role, m.content) for m in messages]
        yield ChatEvent("done", {})

    monkeypatch.setattr(chat_routes, "stream_chat", fake_stream)
    history = [
        {"role": "user", "content": "my line is: enable secret 9 PastedSecret99x"},
        {"role": "assistant", "content": "The config has radius-server key QuotedKey77y in it."},
        {"role": "user", "content": "thanks"},
    ]

    response = client.post("/api/ai/chat", json={"messages": history})

    assert response.status_code == 200
    sent = str(seen["messages"])
    assert "PastedSecret99x" not in sent and "QuotedKey77y" not in sent
    assert [role for role, _ in seen["messages"]] == ["user", "assistant", "user"]
    assert seen["messages"][2] == ("user", "thanks")


def test_chat_history_shares_the_token_table_of_the_session(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(client)
    seen: dict[str, object] = {}

    async def fake_stream(config, messages, **kwargs):
        seen["messages"] = [m.content for m in messages]
        seen["system"] = kwargs["system"]
        yield ChatEvent("done", {})

    monkeypatch.setattr(chat_routes, "stream_chat", fake_stream)
    body = {
        "messages": [{"role": "user", "content": "why enable secret 5 abc123hash here?"}],
        "context": {
            "surface": "template_editor",
            "name": "Base",
            "content": "enable secret 5 firsthash1\nenable secret 5 abc123hash\nhostname x",
            "variables": [],
        },
    }

    response = client.post("/api/ai/chat", json=body)

    assert response.status_code == 200
    assert "abc123hash" not in str(seen["messages"])
    # The same value is the same token in the editor state and in the history.
    assert "enable secret 5 __SECRET_2__" in str(seen["system"])
    assert seen["messages"][0] == "why enable secret 5 __SECRET_2__ here?"


def test_chat_validates_the_request_body(client: TestClient) -> None:
    _configure(client)

    assert client.post("/api/ai/chat", json={"messages": []}).status_code == 422
    bad_role = {"messages": [{"role": "system", "content": "x"}]}
    assert client.post("/api/ai/chat", json=bad_role).status_code == 422


def test_connection_test_works_before_enabling(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(client, enabled=False)

    async def fake_check(config):
        return {"ok": True}

    monkeypatch.setattr(settings_routes, "check_connection", fake_check)

    assert client.post("/api/ai/settings/test").json() == {"ok": True}


def test_connection_test_without_key_is_a_conflict(client: TestClient) -> None:
    response = client.post("/api/ai/settings/test")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "ai_assistant_not_configured"


def _dependency_names(route: APIRoute) -> set[str]:
    names: set[str] = set()

    def walk(dependant) -> None:
        for sub in dependant.dependencies:
            names.add(getattr(sub.call, "__name__", ""))
            walk(sub)

    walk(route.dependant)
    return names


def test_provider_calling_routes_are_rate_limited() -> None:
    by_path = {r.path: r for r in router.routes if isinstance(r, APIRoute)}

    assert "rate_limited_ai-chat" in _dependency_names(by_path["/ai/chat"])
    assert "rate_limited_ai-test" in _dependency_names(by_path["/ai/settings/test"])


def test_saving_settings_is_rate_limited() -> None:
    patch_route = next(
        r for r in router.routes if isinstance(r, APIRoute) and r.methods == {"PATCH"}
    )
    get_route = next(
        r
        for r in router.routes
        if isinstance(r, APIRoute) and r.path == "/ai/settings" and r.methods == {"GET"}
    )

    assert "rate_limited_ai-settings" in _dependency_names(patch_route)
    assert "rate_limited_ai-settings" not in _dependency_names(get_route)


def test_chat_releases_the_db_session_before_streaming(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(client)
    closed_when_stream_started: list[bool] = []

    async def fake_stream(config, messages, **kwargs):
        closed_when_stream_started.append(SESSIONS[-1].close.called)
        yield ChatEvent("done", {})

    monkeypatch.setattr(chat_routes, "stream_chat", fake_stream)

    client.post("/api/ai/chat", json={"messages": [{"role": "user", "content": "hi"}]})

    assert closed_when_stream_started == [True]


def test_connection_test_releases_the_db_session_before_the_provider_call(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(client)
    closed_at_call: list[bool] = []

    async def fake_check(config):
        closed_at_call.append(SESSIONS[-1].close.called)
        return {"ok": True}

    monkeypatch.setattr(settings_routes, "check_connection", fake_check)

    client.post("/api/ai/settings/test")

    assert closed_at_call == [True]


def test_chat_with_editor_context_gets_the_template_tools_and_prompt(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(client)
    seen: dict[str, object] = {}

    async def fake_stream(config, messages, **kwargs):
        seen["tools"] = [spec.name for spec in kwargs["toolbox"].specs()]
        seen["system"] = kwargs["system"]
        yield ChatEvent("done", {})

    monkeypatch.setattr(chat_routes, "stream_chat", fake_stream)

    body = {
        "messages": [{"role": "user", "content": "add ntp"}],
        "context": {
            "surface": "template_editor",
            "name": "Base",
            "content": "hostname {{ device.name }}",
            "variables": [
                {"name": "nautobot", "type": "auto", "value": "DEVICE-DATA", "is_auto": True}
            ],
        },
    }
    response = client.post("/api/ai/chat", json=body)

    assert response.status_code == 200
    assert "propose_template" in seen["tools"]
    assert "DEVICE-DATA" not in str(seen["system"])
    assert "hostname {{ device.name }}" in str(seen["system"])


def test_chat_rejects_an_unknown_surface_or_oversized_content(client: TestClient) -> None:
    _configure(client)
    msg = [{"role": "user", "content": "hi"}]

    unknown = client.post("/api/ai/chat", json={"messages": msg, "context": {"surface": "x"}})
    huge = client.post(
        "/api/ai/chat",
        json={
            "messages": msg,
            "context": {"surface": "template_editor", "content": "a" * 200001},
        },
    )

    assert unknown.status_code == 422 and huge.status_code == 422


def test_chat_with_workflow_context_gets_the_workflow_tools(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(client)
    seen: dict[str, object] = {}

    async def fake_stream(config, messages, **kwargs):
        seen["tools"] = [spec.name for spec in kwargs["toolbox"].specs()]
        seen["system"] = kwargs["system"]
        yield ChatEvent("done", {})

    monkeypatch.setattr(chat_routes, "stream_chat", fake_stream)
    client.app.state.plugin_service = PluginRegistryService(  # type: ignore[attr-defined]
        PluginRepository(plugins_file=settings.plugins_file)
    )

    body = {
        "messages": [{"role": "user", "content": "add attributes"}],
        "context": {
            "surface": "workflow_editor",
            "name": "Backups",
            "canvas_nodes": [],
            "canvas_edges": [],
        },
    }
    response = client.post("/api/ai/chat", json=body)

    assert response.status_code == 200
    assert "propose_workflow" in seen["tools"] and "propose_template" not in seen["tools"]
    assert "<canvas_state>" in str(seen["system"])


def test_the_saved_wiki_of_the_workflow_reaches_the_prompt(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The route reads the workflow's notes while the DB session is open, as the user, and hands
    them to the session (nothing else in the request carries them)."""
    _configure(client)
    seen: dict[str, object] = {}
    read: list[tuple[int, int]] = []

    class FakeNotesReader:
        def __init__(self, user_id: int) -> None:
            self.user_id = user_id

        def read_notes_sync(self, workflow_id: int) -> str:
            read.append((self.user_id, workflow_id))
            return "Backups run nightly before the change window."

    async def fake_stream(config, messages, **kwargs):
        seen["system"] = kwargs["system"]
        yield ChatEvent("done", {})

    monkeypatch.setattr(chat_routes, "stream_chat", fake_stream)
    monkeypatch.setattr(chat_routes, "DbWorkflowNotesReader", FakeNotesReader)
    monkeypatch.setattr(chat_routes, "try_load_visible_secret_values", lambda _uid: [])
    client.app.state.plugin_service = PluginRegistryService(  # type: ignore[attr-defined]
        PluginRepository(plugins_file=settings.plugins_file)
    )
    body = {
        "messages": [{"role": "user", "content": "what does this workflow do?"}],
        "context": {"surface": "workflow_editor", "workflow_id": 12, "canvas_nodes": []},
    }

    response = client.post("/api/ai/chat", json=body)

    assert response.status_code == 200
    assert read == [(1, 12)]
    assert "Backups run nightly before the change window." in str(seen["system"])


def _workflow_chat(client: TestClient, monkeypatch: pytest.MonkeyPatch, granted: set[str]):
    """Post a workflow-editor chat where the user holds only ``granted`` workflows:* actions."""
    _configure(client)
    seen: dict[str, object] = {}

    async def fake_stream(config, messages, **kwargs):
        seen["tools"] = [spec.name for spec in kwargs["toolbox"].specs()]
        yield ChatEvent("done", {})

    monkeypatch.setattr(chat_routes, "stream_chat", fake_stream)
    monkeypatch.setattr(
        RBACService,
        "has_permission",
        lambda self, _uid, resource, action: resource != "workflows" or action in granted,
    )
    client.app.state.plugin_service = PluginRegistryService(  # type: ignore[attr-defined]
        PluginRepository(plugins_file=settings.plugins_file)
    )
    body = {
        "messages": [{"role": "user", "content": "add attributes"}],
        "context": {"surface": "workflow_editor", "canvas_nodes": [], "canvas_edges": []},
    }
    return client.post("/api/ai/chat", json=body), seen


def test_workflow_surface_requires_workflows_read(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    response, seen = _workflow_chat(client, monkeypatch, granted=set())

    assert response.status_code == 403
    assert "tools" not in seen


def test_propose_workflow_tool_absent_without_write(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    response, seen = _workflow_chat(client, monkeypatch, granted={"read"})

    assert response.status_code == 200
    assert "validate_workflow" in seen["tools"] and "propose_workflow" not in seen["tools"]


def test_workflow_context_without_a_plugin_registry_is_a_503(client: TestClient) -> None:
    _configure(client)
    body = {
        "messages": [{"role": "user", "content": "hi"}],
        "context": {"surface": "workflow_editor"},
    }

    response = client.post("/api/ai/chat", json=body)

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "plugin_registry_unavailable"


def test_oversized_workflow_canvas_is_rejected(client: TestClient) -> None:
    _configure(client)
    huge = [{"id": f"n{i}", "data": {"blob": "x" * 20000}} for i in range(200)]
    body = {
        "messages": [{"role": "user", "content": "hi"}],
        "context": {"surface": "workflow_editor", "canvas_nodes": huge},
    }

    assert client.post("/api/ai/chat", json=body).status_code == 422


def _capture_chat(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    seen: dict[str, object] = {}

    async def fake_stream(config, messages, **kwargs):
        seen["tools"] = [spec.name for spec in kwargs["toolbox"].specs()]
        seen["extras"] = kwargs["toolbox"]._context.extras
        seen["system"] = kwargs["system"]
        seen["budget"] = kwargs["budget"]
        yield ChatEvent("done", {})

    monkeypatch.setattr(chat_routes, "stream_chat", fake_stream)
    return seen


def test_run_viewer_context_gets_read_only_run_tools(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(client)
    seen = _capture_chat(monkeypatch)

    body = {
        "messages": [{"role": "user", "content": "why did it fail"}],
        "context": {"surface": "run_viewer", "run_id": 5},
    }
    response = client.post("/api/ai/chat", json=body)

    assert response.status_code == 200
    assert "get_step_result" in seen["tools"] and "propose_workflow" not in seen["tools"]
    assert "run 5 open" in str(seen["system"])
    assert "shares with you: nothing" in str(seen["system"])


def test_saved_data_sharing_switches_reach_the_run_surface(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(client)
    client.patch("/api/ai/settings", json={"share_content_data": True})
    seen = _capture_chat(monkeypatch)

    body = {
        "messages": [{"role": "user", "content": "hi"}],
        "context": {"surface": "run_viewer"},
    }
    client.post("/api/ai/chat", json=body)

    assert "shares with you: run and device content" in str(seen["system"])


def test_run_viewer_rejects_a_bad_run_id(client: TestClient) -> None:
    _configure(client)
    body = {
        "messages": [{"role": "user", "content": "hi"}],
        "context": {"surface": "run_viewer", "run_id": 0},
    }

    assert client.post("/api/ai/chat", json=body).status_code == 422


def test_inventory_context_gets_the_inventory_tools(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(client)
    seen = _capture_chat(monkeypatch)

    body = {
        "messages": [{"role": "user", "content": "how many core switches"}],
        "context": {"surface": "inventory", "source_id": "nb"},
    }
    response = client.post("/api/ai/chat", json=body)

    assert response.status_code == 200
    assert "resolve_inventory" in seen["tools"] and "propose_workflow" not in seen["tools"]
    assert "nothing about individual devices" in str(seen["system"])


@pytest.mark.parametrize("may_save", [True, False])
def test_inventory_proposal_tool_needs_permission_to_save_inventories(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, may_save: bool
) -> None:
    _configure(client)
    seen = _capture_chat(monkeypatch)
    monkeypatch.setattr(
        RBACService,
        "has_permission",
        lambda self, _uid, resource, action: (
            (resource, action) != ("sources.nautobot", "write") or may_save
        ),
    )
    body = {
        "messages": [{"role": "user", "content": "make an inventory"}],
        "context": {
            "surface": "inventory",
            "source_id": "nb",
            "filter_tree": {"type": "root", "internalLogic": "AND", "items": []},
        },
    }

    response = client.post("/api/ai/chat", json=body)

    assert response.status_code == 200
    assert ("propose_inventory" in seen["tools"]) is may_save
    assert "preview_filter" in seen["tools"]
    assert "current filter is empty" in str(seen["system"])


def test_inventory_context_requires_a_source(client: TestClient) -> None:
    _configure(client)
    body = {"messages": [{"role": "user", "content": "hi"}], "context": {"surface": "inventory"}}

    assert client.post("/api/ai/chat", json=body).status_code == 422


def test_reports_context_gets_report_tools_and_catalog_only_by_default(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(client)
    seen = _capture_chat(monkeypatch)

    body = {
        "messages": [{"role": "user", "content": "devices per site?"}],
        "context": {"surface": "reports"},
    }
    response = client.post("/api/ai/chat", json=body)

    assert response.status_code == 200
    assert "propose_query" in seen["tools"] and "propose_workflow" not in seen["tools"]
    assert "no report values" in str(seen["system"])


def test_report_data_switch_is_saved_and_reaches_the_reports_surface(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(client)
    saved = client.patch("/api/ai/settings", json={"share_report_data": True})
    seen = _capture_chat(monkeypatch)

    client.post(
        "/api/ai/chat",
        json={"messages": [{"role": "user", "content": "hi"}], "context": {"surface": "reports"}},
    )

    assert saved.json()["share_report_data"] is True
    assert "shares with you: report values" in str(seen["system"])


def test_ai_surface_is_404_when_disabled(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ai_deps.settings, "ai_assistant_enabled", False)

    assert client.get("/api/ai/settings").status_code == 404
    assert client.post("/api/ai/chat", json={"messages": []}).status_code == 404
    status_response = client.get("/api/ai/status")
    assert status_response.status_code == 200
    assert status_response.json()["reason"] == "operator_disabled"


class _FakeProxyService:
    saved: dict[str, object] | None = None

    def __init__(self, _db: object) -> None:
        pass

    def get(self) -> object:
        from models.ai_assistant import AiProxySettingsResponse

        return AiProxySettingsResponse(
            enabled=True,
            url="http://10.1.1.1:3128",
            credential_id=3,
            credential_name="corp-proxy",
            bypass_hosts=[],
            configured=True,
        )

    def update(self, data: object, *, actor_user_id: int | None = None) -> object:
        _FakeProxyService.saved = {**data.model_dump(), "actor": actor_user_id}  # type: ignore[attr-defined]
        return self.get()


def test_proxy_endpoints_require_admin(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings_routes, "AiProxySettingsService", _FakeProxyService)
    monkeypatch.setattr(RBACService, "has_role", lambda self, *_a, **_k: False)

    assert client.get("/api/ai/proxy").status_code == 403
    assert client.put("/api/ai/proxy", json={"enabled": False}).status_code == 403
    assert _FakeProxyService.saved is None


def test_proxy_admin_roundtrip_returns_no_secret(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings_routes, "AiProxySettingsService", _FakeProxyService)
    monkeypatch.setattr(RBACService, "has_role", lambda self, *_a, **_k: True)

    saved = client.put(
        "/api/ai/proxy",
        json={"enabled": True, "url": "http://10.1.1.1:3128", "credential_id": 3},
    )

    assert saved.status_code == 200
    assert _FakeProxyService.saved is not None and _FakeProxyService.saved["actor"] == 1
    assert saved.json()["credential_name"] == "corp-proxy"
    assert "password" not in saved.text
    assert client.get("/api/ai/proxy").status_code == 200


def test_proxy_rejects_unknown_fields(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(RBACService, "has_role", lambda self, *_a, **_k: True)
    response = client.put("/api/ai/proxy", json={"enabled": True, "password": "x"})
    assert response.status_code == 422


def test_general_context_gets_the_batfish_and_result_tools(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(client)
    seen = _capture_chat(monkeypatch)

    body = {
        "messages": [{"role": "user", "content": "which route does 10.1.2.3 use on r1?"}],
        "context": {"surface": "general"},
    }
    response = client.post("/api/ai/chat", json=body)

    assert response.status_code == 200
    assert {"get_routes", "get_traceroute", "query_result", "fetch_slice"} <= set(seen["tools"])
    assert "propose_workflow" not in seen["tools"]
    assert "Data the user shares with you" in str(seen["system"])


@pytest.mark.parametrize("may_query", [True, False])
def test_general_batfish_tools_need_the_batfish_query_permission(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, may_query: bool
) -> None:
    _configure(client)
    seen = _capture_chat(monkeypatch)
    monkeypatch.setattr(
        RBACService,
        "has_permission",
        lambda self, _uid, resource, action: (
            (resource, action) != ("sources.batfish", "query") or may_query
        ),
    )

    response = client.post(
        "/api/ai/chat",
        json={"messages": [{"role": "user", "content": "hi"}], "context": {"surface": "general"}},
    )

    assert response.status_code == 200
    assert ("get_routes" in seen["tools"]) is may_query


def test_general_context_rejects_extra_fields(client: TestClient) -> None:
    _configure(client)
    body = {
        "messages": [{"role": "user", "content": "hi"}],
        "context": {"surface": "general", "network": "x"},
    }

    assert client.post("/api/ai/chat", json=body).status_code == 422


# -- device commands (doc/AI_TOOL_CHAIN.md §29) -----------------------------------------------


def _device_result(**overrides):
    from services.ai_assistant.device_exec_service import DeviceCommandResult

    base = {
        "success": True,
        "error": None,
        "device_name": "LAB",
        "commands": ("show running-config",),
        "output": "$ show running-config\nhostname LAB",
        "truncated": False,
        "handle": "res_0123456789ab",
    }
    base.update(overrides)
    return DeviceCommandResult(**base)


class _FakeExecutor:
    def __init__(self, result=None, error: Exception | None = None) -> None:
        self.result, self.error, self.calls = result or _device_result(), error, []

    async def execute(self, *, user_id, token, credential_id, network_driver=None):
        self.calls.append((user_id, token, credential_id, network_driver))
        if self.error:
            raise self.error
        return self.result


def _register_domain_error_handler(client: TestClient) -> None:
    """The real app maps ``DomainError`` to its status; add the same before the first request."""
    from fastapi import Request
    from fastapi.responses import JSONResponse

    from core.domain_exceptions import DomainError

    @client.app.exception_handler(DomainError)
    async def _handler(_request: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@pytest.fixture
def device_client(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, dict]:
    monkeypatch.setattr(settings, "ai_device_commands_enabled", True)
    _register_domain_error_handler(client)
    _configure(client)
    client.patch("/api/ai/settings", json={"share_content_data": True})
    holder: dict = {"executor": _FakeExecutor()}
    client.app.dependency_overrides[exec_routes.get_device_executor] = lambda: holder["executor"]
    return client, holder


_CONFIRM = {"token": "signed.token", "credential_id": 11}


def test_confirming_runs_the_executor_as_the_calling_user(device_client) -> None:
    client, holder = device_client

    response = client.post("/api/ai/exec/device-command", json=_CONFIRM)

    assert response.status_code == 200, response.text
    assert holder["executor"].calls == [(1, "signed.token", 11, None)]
    assert response.json() == {
        "success": True,
        "error": None,
        "device_name": "LAB",
        "commands": ["show running-config"],
        "output": "$ show running-config\nhostname LAB",
        "truncated": False,
        "handle": "res_0123456789ab",
        "parser": "none",
        "parsed_handle": None,
        "parsed_text": "",
        "parse_errors": [],
    }


def test_a_parsed_result_is_returned_with_its_handle_and_errors(device_client) -> None:
    client, holder = device_client
    holder["executor"] = _FakeExecutor(
        _device_result(
            parser="textfsm",
            parsed_handle="res_aaaaaaaaaaaa",
            parsed_text='[{"command": "show version"}]',
            parse_errors=(("show clock", "No TextFSM template exists"),),
        )
    )

    body = client.post("/api/ai/exec/device-command", json=_CONFIRM).json()

    assert body["parser"] == "textfsm"
    assert body["parsed_handle"] == "res_aaaaaaaaaaaa"
    assert body["parsed_text"] == '[{"command": "show version"}]'
    assert body["parse_errors"] == [
        {"command": "show clock", "error": "No TextFSM template exists"}
    ]


def test_the_confirm_body_cannot_choose_the_parser(device_client) -> None:
    client, _ = device_client

    response = client.post("/api/ai/exec/device-command", json={**_CONFIRM, "parser": "genie"})

    assert response.status_code == 422


def test_the_users_device_type_choice_reaches_the_executor(device_client) -> None:
    client, holder = device_client

    response = client.post(
        "/api/ai/exec/device-command", json={**_CONFIRM, "network_driver": "cisco_xe"}
    )

    assert response.status_code == 200, response.text
    assert holder["executor"].calls == [(1, "signed.token", 11, "cisco_xe")]


def test_turning_content_sharing_off_stops_a_proposal_that_is_still_valid(device_client) -> None:
    client, holder = device_client
    client.patch("/api/ai/settings", json={"share_content_data": False})

    response = client.post("/api/ai/exec/device-command", json=_CONFIRM)

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "content_sharing_off"
    assert holder["executor"].calls == []  # no SSH session, nothing stored


def test_the_assistant_must_be_set_up_to_confirm_a_run(device_client) -> None:
    client, holder = device_client
    client.patch("/api/ai/settings", json={"enabled": False})

    response = client.post("/api/ai/exec/device-command", json=_CONFIRM)

    assert response.status_code in (403, 409)
    assert holder["executor"].calls == []


def test_the_endpoint_does_not_exist_while_the_operator_switch_is_off(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ai_device_commands_enabled", False)
    holder = {"executor": _FakeExecutor()}
    client.app.dependency_overrides[exec_routes.get_device_executor] = lambda: holder["executor"]

    assert client.post("/api/ai/exec/device-command", json=_CONFIRM).status_code == 404
    assert holder["executor"].calls == []


def test_the_endpoint_does_not_exist_while_the_assistant_is_off(
    device_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, holder = device_client
    monkeypatch.setattr(settings, "ai_assistant_enabled", False)

    assert client.post("/api/ai/exec/device-command", json=_CONFIRM).status_code == 404
    assert holder["executor"].calls == []


@pytest.mark.parametrize("missing", [("ai_assistant", "use"), ("netmiko", "execute")])
def test_both_permissions_are_required(
    device_client, monkeypatch: pytest.MonkeyPatch, missing: tuple[str, str]
) -> None:
    client, holder = device_client
    monkeypatch.setattr(
        RBACService,
        "has_permission",
        lambda self, _uid, resource, action: (resource, action) != missing,
    )

    assert client.post("/api/ai/exec/device-command", json=_CONFIRM).status_code == 403
    assert holder["executor"].calls == []


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"token": "t"},
        {"credential_id": 1},
        {"token": "", "credential_id": 1},
        {"token": "t", "credential_id": 0},
        {"token": "t", "credential_id": "x"},
        {"token": "x" * 5000, "credential_id": 1},
        {"token": "t", "credential_id": 1, "commands": ["show version"]},
        {"token": "t", "credential_id": 1, "host": "10.0.0.1"},
        {"token": "t", "credential_id": 1, "device": "LAB"},
        {"token": "t", "credential_id": 1, "network_driver": "rm -rf"},
        {"token": "t", "credential_id": 1, "network_driver": "cisco_ios_telnet"},
        {"token": "t", "credential_id": 1, "network_driver": ["cisco_ios"]},
    ],
)
def test_the_body_is_only_a_token_and_a_credential(device_client, body) -> None:
    client, holder = device_client

    assert client.post("/api/ai/exec/device-command", json=body).status_code == 422
    assert holder["executor"].calls == []


def test_the_endpoint_is_rate_limited() -> None:
    by_path = {r.path: r for r in router.routes if isinstance(r, APIRoute)}

    assert "rate_limited_ai-device-command" in _dependency_names(by_path["/ai/exec/device-command"])


def _errors():
    from services.ai_assistant.command_policy import CommandNotAllowedError
    from services.ai_assistant.device_access import (
        DeviceAccessDeniedError,
        DeviceAmbiguousError,
        DeviceNoAddressError,
        DeviceNotFoundError,
        DeviceUnsupportedPlatformError,
    )
    from services.ai_assistant.device_exec_service import (
        DeviceChangedError,
        InvalidConfirmationError,
        SecretsUnavailableError,
        TooManyRunsError,
    )

    return [
        (InvalidConfirmationError(), 400, "invalid_confirmation"),
        (CommandNotAllowedError("not allowed"), 400, "command_not_allowed"),
        (DeviceNotFoundError(), 404, "device_not_found"),
        (DeviceAmbiguousError(), 409, "device_ambiguous"),
        (DeviceNoAddressError(), 409, "device_no_address"),
        (DeviceUnsupportedPlatformError(), 409, "device_platform_unsupported"),
        (DeviceChangedError(), 409, "device_changed"),
        (DeviceAccessDeniedError(), 403, "device_access_denied"),
        (SecretsUnavailableError(), 503, "secrets_unavailable"),
        (TooManyRunsError(), 429, "too_many_runs"),
    ]


@pytest.mark.parametrize(("error", "status", "code"), _errors(), ids=lambda v: str(v)[:30])
def test_each_failure_has_its_own_status_and_code(device_client, error, status, code) -> None:
    client, holder = device_client
    holder["executor"] = _FakeExecutor(error=error)

    response = client.post("/api/ai/exec/device-command", json=_CONFIRM)

    assert response.status_code == status
    assert response.json()["detail"]["code"] == code
    message = response.json()["detail"]["message"]
    assert message
    if code in {
        "command_not_allowed",
        "device_not_found",
        "device_ambiguous",
        "device_no_address",
        "device_platform_unsupported",
    }:
        assert message == str(error)  # the refusal reason / device problem is shown as it is


def test_an_unexpected_error_is_a_generic_500_without_internals(device_client) -> None:
    client, holder = device_client
    holder["executor"] = _FakeExecutor(error=RuntimeError("secret-internal-detail 10.9.9.9"))

    response = client.post("/api/ai/exec/device-command", json=_CONFIRM)

    assert response.status_code == 500
    assert "secret-internal-detail" not in response.text and "10.9.9.9" not in response.text


def test_a_domain_error_from_the_credential_lookup_keeps_its_status(device_client) -> None:
    from core.domain_exceptions import NotFoundError

    client, holder = device_client
    holder["executor"] = _FakeExecutor(error=NotFoundError("Credential 11 not found"))

    response = client.post("/api/ai/exec/device-command", json=_CONFIRM)

    assert response.status_code == 404


@pytest.mark.parametrize(
    ("switch", "may_execute", "content", "expected"),
    [
        (True, True, True, True),
        (False, True, True, False),
        (True, False, True, False),
        (True, True, False, False),
    ],
)
def test_the_chat_offers_the_device_tool_only_when_all_three_gates_hold(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    switch: bool,
    may_execute: bool,
    content: bool,
    expected: bool,
) -> None:
    _configure(client)
    client.patch("/api/ai/settings", json={"share_content_data": content})
    monkeypatch.setattr(settings, "ai_device_commands_enabled", switch)
    monkeypatch.setattr(chat_routes, "try_load_visible_secret_values", lambda _uid: [])
    monkeypatch.setattr(
        RBACService,
        "has_permission",
        lambda self, _uid, resource, action: (
            (resource, action) != ("netmiko", "execute") or may_execute
        ),
    )
    seen = _capture_chat(monkeypatch)

    client.post(
        "/api/ai/chat",
        json={"messages": [{"role": "user", "content": "hi"}], "context": {"surface": "general"}},
    )

    assert ("propose_device_command" in seen["tools"]) is expected


@pytest.mark.parametrize(
    ("may_read", "content", "expected"),
    [(True, True, True), (False, True, False), (True, False, False)],
)
def test_the_chat_offers_config_backups_only_with_permission_and_content_opt_in(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    may_read: bool,
    content: bool,
    expected: bool,
) -> None:
    _configure(client)
    client.patch("/api/ai/settings", json={"share_content_data": content})
    monkeypatch.setattr(chat_routes, "try_load_visible_secret_values", lambda _uid: [])
    monkeypatch.setattr(
        RBACService,
        "has_permission",
        lambda self, _uid, resource, action: (
            (resource, action) != ("git.files", "read") or may_read
        ),
    )
    seen = _capture_chat(monkeypatch)

    client.post(
        "/api/ai/chat",
        json={"messages": [{"role": "user", "content": "hi"}], "context": {"surface": "general"}},
    )

    assert ("get_config_backup" in seen["tools"]) is expected
    assert ("list_config_backups" in seen["tools"]) is expected


def test_other_surfaces_never_get_the_device_tool(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(client)
    client.patch("/api/ai/settings", json={"share_content_data": True})
    monkeypatch.setattr(settings, "ai_device_commands_enabled", True)
    monkeypatch.setattr(chat_routes, "try_load_visible_secret_values", lambda _uid: [])
    seen = _capture_chat(monkeypatch)

    client.post(
        "/api/ai/chat",
        json={
            "messages": [{"role": "user", "content": "hi"}],
            "context": {"surface": "run_viewer", "run_id": 5},
        },
    )

    assert "propose_device_command" not in seen["tools"]


@pytest.mark.parametrize(("has_source", "expected"), [(True, True), (False, False)])
def test_genie_is_offered_only_when_exactly_one_pyats_source_is_usable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, has_source: bool, expected: bool
) -> None:
    _configure(client)
    client.patch("/api/ai/settings", json={"share_content_data": True})
    monkeypatch.setattr(settings, "ai_device_commands_enabled", True)
    monkeypatch.setattr(chat_routes, "try_load_visible_secret_values", lambda _uid: [])
    monkeypatch.setattr(general_capabilities, "has_pyats_source", lambda _uid: has_source)
    monkeypatch.setattr(RBACService, "has_permission", lambda self, _uid, resource, action: True)
    seen = _capture_chat(monkeypatch)

    client.post(
        "/api/ai/chat",
        json={"messages": [{"role": "user", "content": "hi"}], "context": {"surface": "general"}},
    )

    assert "parse_command_output" in seen["tools"]
    assert ("genie_parser" in seen["extras"]) is expected


# -- download of parsed rows (doc/AI_TOOL_CHAIN.md §43) ----------------------------------------


@pytest.fixture
def rows_client(device_client):
    """The device client with an in-memory result store holding a parsed handle of user 1."""
    import asyncio

    from _ai_helpers import InMemoryResultBackend

    from services.ai_assistant.data_sharing import DataClass
    from services.ai_assistant.results.store import (
        ResultStore,
        StoredResult,
    )

    client, _ = device_client
    store = ResultStore(InMemoryResultBackend())
    client.app.dependency_overrides[results_routes.get_result_store] = lambda: store

    def put(user_id=1, **kw):
        base = {
            "kind": "parsed_output",
            "data_classes": frozenset({DataClass.CONTENT}),
            "rows": [{"_command": "show version", "hostname": "r1"}],
            "meta": {"parser": "textfsm", "source_handle": "res_aaaaaaaaaaaa"},
        }
        base.update(kw)
        return asyncio.run(store.put(user_id, StoredResult(**base)))

    return client, put, store


def test_the_full_parsed_rows_can_be_fetched_by_their_owner(rows_client) -> None:
    client, put, _ = rows_client

    response = client.get(f"/api/ai/results/{put()}/rows")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "parser": "textfsm",
        "rows": [{"_command": "show version", "hostname": "r1"}],
    }


@pytest.mark.parametrize("handle", ["res_000000000000", "not-a-handle", "res_ZZZZ"])
def test_an_unknown_or_malformed_handle_is_404(rows_client, handle) -> None:
    client, _, _ = rows_client

    assert client.get(f"/api/ai/results/{handle}/rows").status_code == 404


def test_another_users_handle_is_404(rows_client) -> None:
    client, put, _ = rows_client

    assert client.get(f"/api/ai/results/{put(user_id=2)}/rows").status_code == 404


def test_only_parsed_rows_are_downloadable_not_raw_output(rows_client) -> None:
    client, put, _ = rows_client
    raw = put(kind="device_command", rows=None, text="hostname LAB")

    assert client.get(f"/api/ai/results/{raw}/rows").status_code == 404


def test_turning_content_sharing_off_stops_the_download(rows_client) -> None:
    client, put, _ = rows_client
    handle = put()
    client.patch("/api/ai/settings", json={"share_content_data": False})

    response = client.get(f"/api/ai/results/{handle}/rows")

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "content_sharing_off"


def test_a_download_needs_every_class_the_result_was_stored_under(rows_client, monkeypatch) -> None:
    # AT4-01: a content result that also holds addresses closes when addresses go off.
    from services.ai_assistant.data_sharing import DataClass

    monkeypatch.setattr(
        settings, "ai_allowed_data", frozenset({"inventory", "addresses", "content"})
    )
    client, put, _ = rows_client
    handle = put(data_classes=frozenset({DataClass.CONTENT, DataClass.ADDRESSES}))
    client.patch("/api/ai/settings", json={"share_inventory_data": False})

    refused = client.get(f"/api/ai/results/{handle}/rows")

    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "data_sharing_off"
    client.patch(
        "/api/ai/settings", json={"share_inventory_data": True, "share_device_addresses": True}
    )
    assert client.get(f"/api/ai/results/{handle}/rows").status_code == 200


def test_an_unavailable_store_is_503(rows_client) -> None:
    from services.ai_assistant.results.store import ResultStoreUnavailableError

    client, _, store = rows_client

    async def down(*_args):
        raise ResultStoreUnavailableError

    store.get = down  # type: ignore[method-assign]

    assert client.get("/api/ai/results/res_000000000000/rows").status_code == 503


# -- download of a backed-up config (doc/AI_TOOL_CHAIN.md section 30) --------------------------


def _config_put(put, **kw):
    base = {
        "kind": "config_backup",
        "rows": None,
        "text": "hostname LAB\n",
        "meta": {
            "device": "LAB",
            "kind": "running",
            "repository": "backups",
            "committed_at": "2026-11-01T10:00:00+00:00",
        },
    }
    base.update(kw)
    return put(**base)


def test_the_config_text_must_not_be_cached_by_the_browser(rows_client) -> None:
    client, put, _ = rows_client

    response = client.get(f"/api/ai/results/{_config_put(put)}/text")

    assert response.headers["cache-control"] == "no-store"


def test_the_config_download_needs_git_file_access_again(rows_client, monkeypatch) -> None:
    client, put, _ = rows_client
    handle = _config_put(put)
    monkeypatch.setattr(
        RBACService,
        "has_permission",
        lambda self, _uid, resource, action: (resource, action) != ("git.files", "read"),
    )

    response = client.get(f"/api/ai/results/{handle}/text")

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "config_access_denied"


def test_the_config_download_is_audited_without_content(rows_client, caplog) -> None:
    import logging

    client, put, _ = rows_client

    with caplog.at_level(logging.INFO):
        client.get(f"/api/ai/results/{_config_put(put)}/text")

    lines = [
        r.getMessage() for r in caplog.records if "ai_assistant_config_download" in r.getMessage()
    ]
    assert len(lines) == 1
    assert "user_id=1" in lines[0] and "device=LAB" in lines[0]
    assert "hostname LAB" not in lines[0]


def test_a_config_text_can_be_fetched_by_its_owner(rows_client) -> None:
    client, put, _ = rows_client

    response = client.get(f"/api/ai/results/{_config_put(put)}/text")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "device": "LAB",
        "kind": "running",
        "committed_at": "2026-11-01T10:00:00+00:00",
        "text": "hostname LAB\n",
    }


@pytest.mark.parametrize("handle", ["res_000000000000", "not-a-handle", "res_ZZZZ"])
def test_config_text_unknown_or_malformed_handle_is_404(rows_client, handle) -> None:
    client, _, _ = rows_client

    assert client.get(f"/api/ai/results/{handle}/text").status_code == 404


def test_config_text_of_another_user_is_404(rows_client) -> None:
    client, put, _ = rows_client

    assert client.get(f"/api/ai/results/{_config_put(put, user_id=2)}/text").status_code == 404


def test_only_config_backups_are_served_as_text(rows_client) -> None:
    client, put, _ = rows_client
    raw = put(kind="device_command", rows=None, text="show version output")

    assert client.get(f"/api/ai/results/{raw}/text").status_code == 404
    # and a config handle is not a parsed-rows handle
    assert client.get(f"/api/ai/results/{_config_put(put)}/rows").status_code == 404


def test_turning_content_sharing_off_stops_the_config_download(rows_client) -> None:
    client, put, _ = rows_client
    handle = _config_put(put)
    client.patch("/api/ai/settings", json={"share_content_data": False})

    response = client.get(f"/api/ai/results/{handle}/text")

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "content_sharing_off"


def test_config_text_with_an_unavailable_store_is_503(rows_client) -> None:
    from services.ai_assistant.results.store import ResultStoreUnavailableError

    client, _, store = rows_client

    async def down(*_args):
        raise ResultStoreUnavailableError

    store.get = down  # type: ignore[method-assign]

    assert client.get("/api/ai/results/res_000000000000/text").status_code == 503


def test_the_device_type_choices_in_the_request_model_match_the_resolver_list() -> None:
    from typing import get_args

    from models.ai_assistant import DeviceDriver
    from services.ai_assistant.device_access import DEVICE_DRIVERS

    assert set(get_args(DeviceDriver)) == set(DEVICE_DRIVERS)


# -- confirmed workflow runs (doc/AI_TOOL_CHAIN.md section 16) ---------------------------------


class _FakeRunExecutor:
    def __init__(self, error: Exception | None = None) -> None:
        self.error, self.calls = error, []

    async def execute(self, *, user_id, token, credentials=None, free_ip_driver=None):
        self.calls.append((user_id, token))
        self.extra = (credentials, free_ip_driver)
        if self.error:
            raise self.error
        from services.ai_assistant.workflow_run_exec import StartedRun

        return StartedRun(run_id=42, workflow_id=5)


def _run_client(client: TestClient, error: Exception | None = None):
    _register_domain_error_handler(client)
    _configure(client)
    executor = _FakeRunExecutor(error)
    client.app.dependency_overrides[exec_routes.get_workflow_run_executor] = lambda: executor
    return executor


_RUN_CONFIRM = {"token": "signed.token"}


def test_confirming_a_workflow_run_starts_it_as_the_calling_user(client: TestClient) -> None:
    executor = _run_client(client)

    response = client.post("/api/ai/exec/workflow-run", json=_RUN_CONFIRM)

    assert response.status_code == 200, response.text
    assert response.json() == {"run_id": 42, "workflow_id": 5}
    assert executor.calls == [(1, "signed.token")]


def test_the_users_credential_and_device_type_reach_the_executor(client: TestClient) -> None:
    executor = _run_client(client)

    response = client.post(
        "/api/ai/exec/workflow-run",
        json={**_RUN_CONFIRM, "credentials": {"cred": "lab-ssh"}, "free_ip_driver": "cisco_xe"},
    )

    assert response.status_code == 200, response.text
    assert executor.extra == ({"cred": "lab-ssh"}, "cisco_xe")


def test_an_invalid_start_is_a_400_with_our_message(client: TestClient) -> None:
    from services.ai_assistant.released_run_builder import ReleasedRunError

    _run_client(client, ReleasedRunError("Choose a credential for: cred"))

    response = client.post("/api/ai/exec/workflow-run", json=_RUN_CONFIRM)

    assert response.status_code == 400
    assert response.json()["detail"] == {
        "code": "invalid_workflow_start",
        "message": "Choose a credential for: cred",
    }


def test_a_bad_workflow_run_token_is_a_400(client: TestClient) -> None:
    from services.ai_assistant.workflow_run_token import InvalidRunTokenError

    _run_client(client, InvalidRunTokenError())

    response = client.post("/api/ai/exec/workflow-run", json=_RUN_CONFIRM)

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "invalid_confirmation"


def test_a_confirmation_store_outage_is_a_503_and_starts_nothing(client: TestClient) -> None:
    from services.ai_assistant.token_once import ConfirmationStoreUnavailableError

    _run_client(client, ConfirmationStoreUnavailableError())

    response = client.post("/api/ai/exec/workflow-run", json=_RUN_CONFIRM)

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "confirmation_unavailable"


def test_an_unreleased_workflow_is_a_403(client: TestClient) -> None:
    from services.ai_assistant.released_workflow_reader import ReleasedWorkflowAccessError

    _run_client(client, ReleasedWorkflowAccessError())

    response = client.post("/api/ai/exec/workflow-run", json=_RUN_CONFIRM)

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "workflow_not_released"


def test_a_domain_error_reaches_the_client(client: TestClient) -> None:
    from core.domain_exceptions import ValidationFailedError

    _run_client(client, ValidationFailedError("This workflow is no longer released"))

    response = client.post("/api/ai/exec/workflow-run", json=_RUN_CONFIRM)

    assert response.status_code in (400, 422)
    assert "no longer released" in str(response.json())


@pytest.mark.parametrize("missing", [("ai_assistant", "use"), ("workflows", "execute")])
def test_a_workflow_run_needs_both_permissions(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, missing: tuple[str, str]
) -> None:
    executor = _run_client(client)
    monkeypatch.setattr(
        RBACService,
        "has_permission",
        lambda self, _uid, resource, action: (resource, action) != missing,
    )

    assert client.post("/api/ai/exec/workflow-run", json=_RUN_CONFIRM).status_code == 403
    assert executor.calls == []


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"token": ""},
        {"token": "t", "workflow_id": 9},
        {"token": "t", "run_inputs": {}},
        {"token": "t", "devices": ["10.0.0.1"]},
        {"token": "t", "free_ip_driver": "rm -rf"},
        {"token": "t", "credentials": {"a": 1}},
        {"token": "t", "credentials": ["a"]},
    ],
)
def test_the_workflow_run_body_carries_only_the_token(client: TestClient, body: dict) -> None:
    executor = _run_client(client)

    assert client.post("/api/ai/exec/workflow-run", json=body).status_code == 422
    assert executor.calls == []


def test_the_workflow_run_endpoint_is_absent_while_the_assistant_is_off(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    executor = _run_client(client)
    monkeypatch.setattr(settings, "ai_assistant_enabled", False)

    assert client.post("/api/ai/exec/workflow-run", json=_RUN_CONFIRM).status_code == 404
    assert executor.calls == []


def test_a_changed_release_says_so_under_the_same_code(client: TestClient) -> None:
    from services.ai_assistant.released_workflow_reader import ReleasedWorkflowAccessError

    _run_client(client, ReleasedWorkflowAccessError("changed or released again. Ask again."))

    response = client.post("/api/ai/exec/workflow-run", json=_RUN_CONFIRM)

    assert response.status_code == 403
    assert response.json()["detail"] == {
        "code": "workflow_not_released",
        "message": "changed or released again. Ask again.",
    }


def _chat_general(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    monkeypatch.setattr(chat_routes, "try_load_visible_secret_values", lambda _uid: [])
    seen = _capture_chat(monkeypatch)
    client.post(
        "/api/ai/chat",
        json={"messages": [{"role": "user", "content": "hi"}], "context": {"surface": "general"}},
    )
    return seen


def test_the_general_chat_uses_the_default_token_budget_without_a_user_cap(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from services.ai_assistant.agent_loop import DEFAULT_TURN_TOKENS

    _configure(client)

    seen = _chat_general(client, monkeypatch)

    assert seen["budget"].max_total_tokens == DEFAULT_TURN_TOKENS  # type: ignore[attr-defined]


def test_the_general_chat_uses_the_users_own_token_cap(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(client)
    client.patch("/api/ai/settings", json={"max_turn_tokens": 900_000})

    seen = _chat_general(client, monkeypatch)

    budget = seen["budget"]
    assert budget.max_total_tokens == 900_000  # type: ignore[attr-defined]
    # Only the token figure changes; steps and time keep the surface's values.
    assert budget.max_tool_steps == 16  # type: ignore[attr-defined]


def test_the_users_token_cap_does_not_add_a_budget_to_a_surface_without_one(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(client)
    client.patch("/api/ai/settings", json={"max_turn_tokens": 900_000})
    seen = _capture_chat(monkeypatch)

    client.post(
        "/api/ai/chat",
        json={
            "messages": [{"role": "user", "content": "hi"}],
            "context": {"surface": "template_editor", "name": "Base", "content": "x"},
        },
    )

    assert seen["budget"].max_total_tokens is None  # type: ignore[attr-defined]


# -- confirmed reports ---------------------------------------------------------------------------


class _FakeReportExecutor:
    def __init__(self, error: Exception | None = None) -> None:
        self.error, self.calls = error, []

    def execute(self, *, user_id, actor_name, token):
        self.calls.append((user_id, actor_name, token))
        if self.error:
            raise self.error
        from services.ai_assistant.report_run_exec import GeneratedReport

        return GeneratedReport(
            snapshot_id=9, name="Serials - now", status="partial", sections_failed=1
        )


def _report_client(client: TestClient, error: Exception | None = None) -> _FakeReportExecutor:
    _register_domain_error_handler(client)
    _configure(client)
    executor = _FakeReportExecutor(error)
    client.app.dependency_overrides[exec_routes.get_report_run_executor] = lambda: executor
    return executor


def test_confirming_a_report_generates_it_as_the_calling_user(client: TestClient) -> None:
    executor = _report_client(client)

    response = client.post("/api/ai/exec/report-generate", json={"token": "signed.token"})

    assert response.status_code == 200, response.text
    assert response.json() == {
        "snapshot_id": 9,
        "name": "Serials - now",
        "status": "partial",
        "sections_failed": 1,
    }
    assert executor.calls[0][0] == 1 and executor.calls[0][2] == "signed.token"


def test_a_bad_report_token_is_a_400(client: TestClient) -> None:
    from services.ai_assistant.report_run_token import InvalidReportTokenError

    _report_client(client, InvalidReportTokenError())

    response = client.post("/api/ai/exec/report-generate", json={"token": "x.y"})

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "invalid_confirmation"


def test_a_report_that_cannot_be_generated_is_a_400_with_our_message(client: TestClient) -> None:
    from services.reports.report_service import InvalidReportError

    _report_client(client, InvalidReportError("template 4 is not an active report template"))

    response = client.post("/api/ai/exec/report-generate", json={"token": "x.y"})

    assert response.status_code == 400
    assert response.json()["detail"] == {
        "code": "invalid_report",
        "message": "template 4 is not an active report template",
    }


def test_an_unexpected_failure_is_a_sanitized_500(client: TestClient) -> None:
    _report_client(client, RuntimeError("secret detail"))

    response = client.post("/api/ai/exec/report-generate", json={"token": "x.y"})

    assert response.status_code == 500
    assert "secret detail" not in response.text


@pytest.mark.parametrize("missing", [("ai_assistant", "use"), ("reports", "write")])
def test_generating_a_report_needs_both_permissions(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, missing: tuple[str, str]
) -> None:
    executor = _report_client(client)
    monkeypatch.setattr(
        RBACService,
        "has_permission",
        lambda self, _uid, resource, action: (resource, action) != missing,
    )

    assert client.post("/api/ai/exec/report-generate", json={"token": "x.y"}).status_code == 403
    assert executor.calls == []


# -- the file comparison card (doc/AI_TOOL_CHAIN.md section 61) ---------------------------------


def _compare_put(put, **kw):
    base = {
        "kind": "compare_result",
        "rows": [
            {"side": "only_in_file", "value": "SN-FILE", "device_name": "", "file_data": "x"},
            {"side": "only_in_nautobot", "value": "SN-NB", "device_name": "dev1", "file_data": ""},
        ],
        "meta": {
            "model_hidden": True,
            "repository": "Gitea CSV",
            "file": "data/compare.csv",
            "key_column": "serial",
            "nautobot_field": "serial",
            "match_mode": "match",
            "case_insensitive": False,
            "filters": {"location": "Berlin"},
            "counts": {"only_in_file": 1, "only_in_nautobot": 1},
            "columns": ["data"],
            "kept": {"only_in_file": 1, "only_in_nautobot": 1},
        },
    }
    base.update(kw)
    return put(**base)


def test_the_comparison_can_be_fetched_by_its_owner(rows_client) -> None:
    client, put, _ = rows_client

    response = client.get(f"/api/ai/results/{_compare_put(put)}/compare")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["repository"] == "Gitea CSV" and body["file"] == "data/compare.csv"
    assert body["counts"] == {"only_in_file": 1, "only_in_nautobot": 1}
    assert body["rows"][0]["value"] == "SN-FILE" and body["partial"] is False
    assert body["columns"] == ["data"] and body["filters"] == {"location": "Berlin"}
    assert response.headers["cache-control"] == "no-store"
    assert "model_hidden" not in response.text


@pytest.mark.parametrize("handle", ["res_000000000000", "not-a-handle", "res_ZZZZ"])
def test_comparison_unknown_or_malformed_handle_is_404(rows_client, handle) -> None:
    client, _, _ = rows_client

    assert client.get(f"/api/ai/results/{handle}/compare").status_code == 404


def test_another_users_comparison_is_404(rows_client) -> None:
    client, put, _ = rows_client

    assert client.get(f"/api/ai/results/{_compare_put(put, user_id=2)}/compare").status_code == 404


def test_only_a_comparison_handle_resolves_here(rows_client) -> None:
    client, put, _ = rows_client

    assert client.get(f"/api/ai/results/{put()}/compare").status_code == 404  # parsed output
    assert client.get(f"/api/ai/results/{_compare_put(put)}/rows").status_code == 404
    assert client.get(f"/api/ai/results/{_compare_put(put)}/text").status_code == 404


@pytest.mark.parametrize(
    "denied", [("git.files", "read"), ("sources.nautobot", "read")], ids=["git", "nautobot"]
)
def test_the_comparison_needs_both_permissions_again(rows_client, monkeypatch, denied) -> None:
    client, put, _ = rows_client
    handle = _compare_put(put)
    monkeypatch.setattr(
        RBACService,
        "has_permission",
        lambda self, _uid, resource, action: (resource, action) != denied,
    )

    response = client.get(f"/api/ai/results/{handle}/compare")

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "compare_access_denied"


def test_the_comparison_needs_no_data_switch(rows_client) -> None:
    client, put, _ = rows_client
    handle = _compare_put(put)
    client.patch("/api/ai/settings", json={"share_content_data": False})

    assert client.get(f"/api/ai/results/{handle}/compare").status_code == 200


def test_a_comparison_download_is_audited_without_values(rows_client, caplog) -> None:
    import logging

    client, put, _ = rows_client

    with caplog.at_level(logging.INFO):
        client.get(f"/api/ai/results/{_compare_put(put)}/compare")

    lines = [
        r.getMessage() for r in caplog.records if "ai_assistant_file_compare" in r.getMessage()
    ]
    assert len(lines) == 1
    assert "user_id=1" in lines[0] and "SN-FILE" not in lines[0] and "SN-NB" not in lines[0]


def _panel_put(put, **kw):
    base = {
        "kind": "port_panel",
        "rows": [{"name": "GigabitEthernet1/0/1", "state": "up"}],
        "meta": {
            "model_hidden": True,
            "device": "LAB",
            "layout": {"padding": 16, "blocks": []},
            "layout_origin": "generic",
        },
        "permissions": frozenset({"netmiko:execute"}),
    }
    base.update(kw)
    return put(**base)


def test_the_port_panel_can_be_fetched_by_its_owner(rows_client) -> None:
    client, put, _ = rows_client

    response = client.get(f"/api/ai/results/{_panel_put(put)}/ports")

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "device": "LAB",
        "layout": {"padding": 16, "blocks": []},
        "layout_origin": "generic",
        "partial": False,
        "ports": [{"name": "GigabitEthernet1/0/1", "state": "up"}],
    }


def test_the_port_panel_route_serves_only_the_callers_panels(rows_client) -> None:
    client, put, _ = rows_client

    assert client.get(f"/api/ai/results/{_panel_put(put, user_id=2)}/ports").status_code == 404
    assert client.get(f"/api/ai/results/{put()}/ports").status_code == 404  # parsed output
    assert client.get(f"/api/ai/results/{_panel_put(put)}/rows").status_code == 404


def test_the_port_panel_needs_the_permission_of_the_run(rows_client, monkeypatch) -> None:
    client, put, _ = rows_client
    handle = _panel_put(put)
    monkeypatch.setattr(
        RBACService,
        "has_permission",
        lambda self, _uid, resource, action: (resource, action) != ("netmiko", "execute"),
    )

    response = client.get(f"/api/ai/results/{handle}/ports")

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "result_access_denied"


def test_the_port_panel_needs_the_content_switch(rows_client) -> None:
    client, put, _ = rows_client
    handle = _panel_put(put)
    client.patch("/api/ai/settings", json={"share_content_data": False})

    response = client.get(f"/api/ai/results/{handle}/ports")

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "content_sharing_off"


def _topology_put(put, **kw):
    base = {
        "kind": "topology",
        "rows": None,
        "text": "flowchart LR",
        "meta": {"model_hidden": True, "title": "Neighbours of LAB", "notes": ["n"]},
        "permissions": frozenset({"netmiko:execute"}),
    }
    base.update(kw)
    return put(**base)


def test_the_topology_can_be_fetched_by_its_owner_only(rows_client) -> None:
    client, put, _ = rows_client

    response = client.get(f"/api/ai/results/{_topology_put(put)}/topology")

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "title": "Neighbours of LAB",
        "source": "flowchart LR",
        "notes": ["n"],
    }
    other = _topology_put(put, user_id=2)
    assert client.get(f"/api/ai/results/{other}/topology").status_code == 404
    assert client.get(f"/api/ai/results/{put()}/topology").status_code == 404


def test_the_topology_needs_the_permission_of_its_source(rows_client, monkeypatch) -> None:
    client, put, _ = rows_client
    handle = _topology_put(put)
    monkeypatch.setattr(
        RBACService,
        "has_permission",
        lambda self, _uid, resource, action: (resource, action) != ("netmiko", "execute"),
    )

    assert client.get(f"/api/ai/results/{handle}/topology").status_code == 403


def test_the_topology_needs_the_content_switch(rows_client) -> None:
    client, put, _ = rows_client
    handle = _topology_put(put)
    client.patch("/api/ai/settings", json={"share_content_data": False})

    assert client.get(f"/api/ai/results/{handle}/topology").status_code == 403


def _walk_put(put):
    return _topology_put(
        put,
        meta={"model_hidden": True, "title": "Walk", "notes": [], "run_id": 42},
        permissions=frozenset({"workflow_runs:read"}),
        data_classes=frozenset({DataClass.CONTENT, DataClass.INVENTORY, DataClass.ADDRESSES}),
    )


def _run_visibility(monkeypatch, *, visible: bool) -> None:
    async def get_run(self, run_id):  # noqa: ANN001, ANN202
        assert run_id == 42
        if not visible:
            raise RunAccessError
        return {}

    monkeypatch.setattr(DbRunReader, "get_run", get_run)


@pytest.mark.parametrize(("visible", "status_code"), [(True, 200), (False, 403)])
def test_a_walk_diagram_needs_the_run_to_be_visible_still(
    rows_client, monkeypatch, visible, status_code
) -> None:
    client, put, _ = rows_client
    client.patch(
        "/api/ai/settings", json={"share_inventory_data": True, "share_device_addresses": True}
    )
    _run_visibility(monkeypatch, visible=visible)

    response = client.get(f"/api/ai/results/{_walk_put(put)}/topology")

    assert response.status_code == status_code, response.text


def test_a_walk_diagram_needs_every_switch_it_was_drawn_under(rows_client, monkeypatch) -> None:
    client, put, _ = rows_client
    client.patch(
        "/api/ai/settings", json={"share_inventory_data": True, "share_device_addresses": False}
    )
    _run_visibility(monkeypatch, visible=True)

    response = client.get(f"/api/ai/results/{_walk_put(put)}/topology")

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "data_sharing_off"


def test_the_comparison_route_reports_an_unavailable_store(rows_client) -> None:
    from services.ai_assistant.results.store import ResultStoreUnavailableError

    client, _, store = rows_client

    async def down(*_args):
        raise ResultStoreUnavailableError

    store.get = down  # type: ignore[method-assign]

    assert client.get("/api/ai/results/res_000000000000/compare").status_code == 503


@pytest.mark.parametrize(
    ("may_read_files", "may_read_nautobot", "has_source", "expected"),
    [
        (True, True, True, True),
        (False, True, True, False),
        (True, False, True, False),
        (True, True, False, False),
    ],
)
def test_the_chat_offers_the_file_comparison_with_both_permissions_and_a_nautobot_source(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    may_read_files: bool,
    may_read_nautobot: bool,
    has_source: bool,
    expected: bool,
) -> None:
    from services.settings.settings_service import SettingsService

    _configure(client)  # no data switch is on: the model never reads a value
    monkeypatch.setattr(chat_routes, "try_load_visible_secret_values", lambda _uid: [])
    denied = {
        ("git.files", "read"): may_read_files,
        ("sources.nautobot", "read"): may_read_nautobot,
    }
    monkeypatch.setattr(
        RBACService,
        "has_permission",
        lambda self, _uid, resource, action: denied.get((resource, action), True),
    )

    class _Summaries:
        sources = [object()] if has_source else []

    monkeypatch.setattr(
        SettingsService, "list_nautobot_source_summaries", lambda self: _Summaries()
    )
    seen = _capture_chat(monkeypatch)

    client.post(
        "/api/ai/chat",
        json={"messages": [{"role": "user", "content": "hi"}], "context": {"surface": "general"}},
    )

    assert ("compare_file_with_nautobot" in seen["tools"]) is expected
    assert ("list_file_repositories" in seen["tools"]) is expected
    assert ("file_compare_reader" in seen["extras"]) is expected


# -- the confirm routes honour the user's enable switch (D2-b) ---------------------------------


def _switch_assistant_off(client: TestClient) -> None:
    assert client.patch("/api/ai/settings", json={"enabled": False}).status_code == 200


def test_a_workflow_run_is_refused_when_the_user_switched_the_assistant_off(
    client: TestClient,
) -> None:
    executor = _run_client(client)
    _switch_assistant_off(client)

    response = client.post("/api/ai/exec/workflow-run", json=_RUN_CONFIRM)

    assert response.status_code == 403, response.text
    assert executor.calls == []


def test_a_report_is_refused_when_the_user_switched_the_assistant_off(
    client: TestClient,
) -> None:
    executor = _report_client(client)
    _switch_assistant_off(client)

    response = client.post("/api/ai/exec/report-generate", json={"token": "x.y"})

    assert response.status_code == 403, response.text
    assert executor.calls == []


def test_a_comparison_is_refused_when_the_user_switched_the_assistant_off(rows_client) -> None:
    client, put, _ = rows_client
    handle = _compare_put(put)
    _switch_assistant_off(client)

    response = client.get(f"/api/ai/results/{handle}/compare")

    assert response.status_code == 403, response.text
    assert response.json()["detail"]["code"] == "ai_assistant_disabled"


def test_a_workflow_run_needs_the_assistant_to_be_configured(client: TestClient) -> None:
    _register_domain_error_handler(client)
    executor = _FakeRunExecutor()
    client.app.dependency_overrides[exec_routes.get_workflow_run_executor] = lambda: executor

    response = client.post("/api/ai/exec/workflow-run", json=_RUN_CONFIRM)

    assert response.status_code in (403, 409), response.text
    assert executor.calls == []


# -- the downloads re-check the permissions the result was produced under (D2-a) ----------------


def _lose(monkeypatch: pytest.MonkeyPatch, resource: str, action: str) -> None:
    monkeypatch.setattr(
        RBACService,
        "has_permission",
        lambda self, _uid, res, act: (res, act) != (resource, action),
    )


def test_parsed_rows_are_refused_once_the_device_permission_is_gone(
    rows_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, put, _ = rows_client
    handle = put(permissions=frozenset({"netmiko:execute"}))
    assert client.get(f"/api/ai/results/{handle}/rows").status_code == 200
    _lose(monkeypatch, "netmiko", "execute")

    response = client.get(f"/api/ai/results/{handle}/rows")

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "result_access_denied"


def test_a_config_text_is_refused_once_its_recorded_permission_is_gone(
    rows_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    from services.ai_assistant.tools.config_backup_tools import HANDLE_KIND

    client, put, _ = rows_client
    handle = put(
        kind=HANDLE_KIND,
        rows=None,
        text="hostname LAB",
        permissions=frozenset({"sources.batfish:query"}),
        meta={"device": "LAB", "kind": "running"},
    )
    assert client.get(f"/api/ai/results/{handle}/text").status_code == 200
    _lose(monkeypatch, "sources.batfish", "query")

    response = client.get(f"/api/ai/results/{handle}/text")

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "result_access_denied"


def test_a_comparison_is_refused_once_its_recorded_permission_is_gone(
    rows_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, put, _ = rows_client
    handle = _compare_put(put, permissions=frozenset({"reports:write"}))
    assert client.get(f"/api/ai/results/{handle}/compare").status_code == 200
    _lose(monkeypatch, "reports", "write")

    response = client.get(f"/api/ai/results/{handle}/compare")

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "result_access_denied"

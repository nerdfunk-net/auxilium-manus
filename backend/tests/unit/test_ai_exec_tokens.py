"""``POST /ai/exec/*`` with real signed tokens (AT13-06, decision D10-d).

The route tests in ``test_ai_assistant_router.py`` replace the executors, so no real token reaches a
route there. Here the executors and the token verifiers are the production ones and only the
service behind each is a fake: the device runner, the released-workflow start and the report
service. Every route refuses an expired token, another user's token and a token of another purpose
with the same 400 and never reaches its service. The 3x3 matrix is the safety net for one shared
signing helper (H11).
"""

from __future__ import annotations

import base64
import time
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import pytest
from _ai_helpers import FakeDeviceResolver, InMemoryResultBackend
from fastapi.testclient import TestClient

from core.config import settings
from models.report_definitions import ReportDefinitionCreate, ReportSection
from models.reports import ReportQuery
from routers import ai_assistant as ai_router_module
from services.ai_assistant import device_token, report_run_exec, report_run_token
from services.ai_assistant import workflow_run_token as run_token
from services.ai_assistant.device_access import ResolvedDevice
from services.ai_assistant.device_exec_service import DeviceCommandExecutor
from services.ai_assistant.report_run_exec import ReportRunExecutor
from services.ai_assistant.results.store import ResultStore
from services.ai_assistant.workflow_run_exec import WorkflowRunExecutor
from tests.unit.test_ai_assistant_router import (  # noqa: F401 (fixtures)
    _configure,
    _register_domain_error_handler,
    allowed,
    client,
    repo,
)
from tests.unit.test_ai_device_exec import FakeRunner

USER = 1  # the user the router test client signs in
OTHER_USER = 2
DEVICE = ResolvedDevice("nb1", "dev-1", "LAB", "10.1.2.3", "cisco_ios", "cisco_ios")
REPORT = ReportDefinitionCreate(
    name="Serial numbers",
    description="All serials",
    sections=[
        ReportSection(
            id="serials",
            title="Serials",
            query=ReportQuery(source="nautobot", dataset="devices", select=["device_name"]),
        )
    ],
)
ROUTES = {
    "device": "/api/ai/exec/device-command",
    "workflow": "/api/ai/exec/workflow-run",
    "report": "/api/ai/exec/report-generate",
}


def _device_token(user_id: int = USER, now: float | None = None) -> str:
    token, _ = device_token.issue_token(
        user_id=user_id,
        source_id=DEVICE.source_id,
        device_id=DEVICE.device_id,
        device_name=DEVICE.name,
        host=DEVICE.host,
        commands=["show version"],
        now=now,
    )
    return token


def _workflow_token(user_id: int = USER, now: float | None = None) -> str:
    token, _ = run_token.issue_run_token(
        user_id=user_id, workflow_id=5, run_inputs={}, devices=[], stamp="stamp-a", now=now
    )
    return token


def _report_token(user_id: int = USER, now: float | None = None) -> str:
    token, _ = report_run_token.issue_report_token(user_id=user_id, report=REPORT, now=now)
    return token


ISSUERS = {"device": _device_token, "workflow": _workflow_token, "report": _report_token}


class FakeReleasedReader:
    """The service behind ``WorkflowRunExecutor``: records what would be started."""

    def __init__(self) -> None:
        self.started: list[dict[str, Any]] = []

    async def start(self, workflow_id: int, **kwargs: Any) -> int:
        self.started.append({"workflow_id": workflow_id, **kwargs})
        return 42


class FakeReportService:
    generated: list[tuple[int, str]] = []

    def __init__(self, _db: object, *, actor_user_id: int) -> None:
        self.actor = actor_user_id

    def generate_adhoc(self, report: ReportDefinitionCreate, *, actor_name: str) -> Any:
        FakeReportService.generated.append((self.actor, report.name))
        content = {"sections": [{"status": "ok"}]}
        return SimpleNamespace(id=9, name=report.name, status="ok", content=content)


@contextmanager
def _no_session():
    yield object()


@pytest.fixture
def wired(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:  # noqa: F811
    """The router with real executors and verifiers; fakes only behind them."""
    monkeypatch.setattr(settings, "secret_key", "k" * 40)
    monkeypatch.setattr(settings, "ai_device_commands_enabled", True)
    monkeypatch.setattr(report_run_exec, "ReportService", FakeReportService)
    FakeReportService.generated = []
    _register_domain_error_handler(client)
    _configure(client)
    assert client.patch("/api/ai/settings", json={"share_content_data": True}).status_code == 200

    resolver, runner, reader = FakeDeviceResolver(DEVICE), FakeRunner(), FakeReleasedReader()
    device_executor = DeviceCommandExecutor(
        resolver,
        runner,
        ResultStore(InMemoryResultBackend()),
        secret_loader=lambda _user_id: [],
        genie_factory=lambda _user_id: None,
    )
    overrides = client.app.dependency_overrides  # type: ignore[attr-defined]
    overrides[ai_router_module.get_device_executor] = lambda: device_executor
    overrides[ai_router_module.get_workflow_run_executor] = lambda: WorkflowRunExecutor(reader)
    overrides[ai_router_module.get_report_run_executor] = lambda: ReportRunExecutor(_no_session)
    return {"client": client, "runner": runner, "reader": reader}


def _post(wired: dict[str, Any], route: str, token: str):
    body: dict[str, Any] = {"token": token}
    if route == "device":
        body["credential_id"] = 11
    return wired["client"].post(ROUTES[route], json=body)


def _services_called(wired: dict[str, Any]) -> list[str]:
    called = []
    if wired["runner"].calls:
        called.append("device")
    if wired["reader"].started:
        called.append("workflow")
    if FakeReportService.generated:
        called.append("report")
    return called


def _assert_refused(response) -> None:
    assert response.status_code == 400, response.text
    assert response.json()["detail"]["code"] == "invalid_confirmation"


@pytest.mark.parametrize("token_kind", sorted(ROUTES))
@pytest.mark.parametrize("route", sorted(ROUTES))
def test_a_token_is_accepted_only_by_the_route_of_its_purpose(
    wired: dict[str, Any], route: str, token_kind: str
) -> None:
    response = _post(wired, route, ISSUERS[token_kind]())

    if route == token_kind:
        assert response.status_code == 200, response.text
        assert _services_called(wired) == [route]
    else:
        _assert_refused(response)
        assert _services_called(wired) == []


@pytest.mark.parametrize("route", sorted(ROUTES))
def test_an_expired_token_is_refused_by_the_route(wired: dict[str, Any], route: str) -> None:
    long_ago = time.time() - run_token.TOKEN_TTL_SECONDS - 1

    _assert_refused(_post(wired, route, ISSUERS[route](now=long_ago)))
    assert _services_called(wired) == []


@pytest.mark.parametrize("route", sorted(ROUTES))
def test_another_users_token_is_refused_by_the_route(wired: dict[str, Any], route: str) -> None:
    _assert_refused(_post(wired, route, ISSUERS[route](user_id=OTHER_USER)))
    assert _services_called(wired) == []


def test_the_services_get_what_the_token_signed(wired: dict[str, Any]) -> None:
    for route in sorted(ROUTES):
        assert _post(wired, route, ISSUERS[route]()).status_code == 200

    [(device, commands, credential_id, user_id)] = wired["runner"].calls
    assert (device.name, commands, credential_id, user_id) == ("LAB", ["show version"], 11, USER)
    [started] = wired["reader"].started
    assert (started["workflow_id"], started["release_stamp"]) == (5, "stamp-a")
    assert FakeReportService.generated == [(USER, "Serial numbers")]


SIGNERS = {"device": device_token, "workflow": run_token, "report": report_run_token}
VERIFIERS = {
    "device": lambda token: device_token.verify_token(token, user_id=USER),
    "workflow": lambda token: run_token.verify_run_token(token, user_id=USER),
    "report": lambda token: report_run_token.verify_report_token(token, user_id=USER),
}


@pytest.mark.parametrize(
    ("purpose", "key_of"),
    [(p, k) for p in sorted(ROUTES) for k in sorted(ROUTES) if p != k],
)
def test_each_purpose_signs_with_its_own_key(
    monkeypatch: pytest.MonkeyPatch, purpose: str, key_of: str
) -> None:
    """A body of the right shape signed with another purpose's key is refused: the payload
    shapes differ today, so this is what keeps the keys apart when one signing helper exists."""
    monkeypatch.setattr(settings, "secret_key", "k" * 40)
    body = ISSUERS[purpose]().split(".")[0]
    signature = base64.urlsafe_b64encode(SIGNERS[key_of]._sign(body.encode())).decode()

    assert VERIFIERS[purpose](ISSUERS[purpose]())  # its own token passes
    with pytest.raises(ValueError):  # each Invalid*TokenError is a ValueError
        VERIFIERS[purpose](f"{body}.{signature}")

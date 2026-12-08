"""The ``ttp`` parser: templates from git, the shim client, the source routes and both steps."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager, contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from services.artifacts import InMemoryArtifactService
from services.network.netmiko.connection import CommandResult
from services.parsing import templates_repository as repo
from services.parsing import ttp_template_files as files
from services.ttp import client as client_module
from services.ttp.client import TtpShimClient
from services.ttp.credentials import TtpCredentials
from services.ttp.errors import TtpAPIError, TtpValidationError
from services.ttp.source_config_service import TtpSourceNotFoundError
from tests.unit._step_helpers import (
    call_step,
    make_context,
    make_device,
    make_run,
    patch_object_session,
    patch_ssh_credential,
)
from workflow_steps.common import ttp_parse
from workflow_steps.run_command import executor as run_command
from workflow_steps.run_command.parsing import parse_run_command_config

CREDENTIALS = TtpCredentials(base_url="http://ttp-shim:8101", token="t" * 40, timeout=30)
STEP_CONFIG = {
    "credential_reference": "x",
    "commands": ["show version", "show run"],
    "parser": "ttp",
    "ttp_source_id": "lab",
    "ttp_template": "a.ttp",
    "parsed_output_key": "out",
}


# --- template files ---------------------------------------------------------------------


def _checkout(monkeypatch, root) -> None:
    @contextmanager
    def work_tree(repository, *, sync):
        assert sync == "never"
        yield SimpleNamespace(path=root)

    monkeypatch.setattr(repo, "git_work_tree", work_tree)
    monkeypatch.setattr(repo, "find_repository", lambda: {"id": 1, "name": "mine"})


@pytest.fixture
def templates(monkeypatch, tmp_path):
    root = tmp_path / "repo"
    (root / "ttp").mkdir(parents=True)
    (root / "ttp" / "a.ttp").write_text("interface {{ i }}\n")
    (root / "ttp" / "b.txt").write_text("hostname {{ h }}\n")
    (root / "ttp" / "notes.md").write_text("x")
    (root / "ttp" / "empty.ttp").write_text("\n")
    (root / "ttp" / "sub").mkdir()
    secret = tmp_path / "secret"
    secret.write_text("TOPSECRET")
    (root / "ttp" / "link.ttp").symlink_to(secret)
    _checkout(monkeypatch, root)
    return root


def test_lists_only_plain_template_files(templates) -> None:
    assert files.list_ttp_templates() == ["a.ttp", "b.txt", "empty.ttp"]


def test_reads_a_template(templates) -> None:
    assert files.read_ttp_template("a.ttp") == "interface {{ i }}\n"


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("../a.ttp", "plain"),
        ("sub/a.ttp", "plain"),
        ("a.py", "plain"),
        ("missing.ttp", "Sync"),
        ("link.ttp", "cannot be read"),
        ("empty.ttp", "empty"),
    ],
)
def test_a_template_that_cannot_be_used_is_refused(templates, name, message) -> None:
    with pytest.raises(repo.CustomTemplatesError, match=message):
        files.read_ttp_template(name)


def test_a_symlinked_ttp_folder_is_refused(monkeypatch, tmp_path) -> None:
    (tmp_path / "elsewhere").mkdir()
    root = tmp_path / "repo"
    root.mkdir()
    (root / "ttp").symlink_to(tmp_path / "elsewhere")
    _checkout(monkeypatch, root)

    with pytest.raises(repo.CustomTemplatesError, match="symlink"):
        files.list_ttp_templates()


def test_without_a_repository_or_folder_the_reason_is_given(monkeypatch, tmp_path) -> None:
    with pytest.raises(repo.CustomTemplatesError, match="No Git repository"):
        files.list_ttp_templates()
    with pytest.raises(repo.CustomTemplatesError, match="No Git repository"):
        files.read_ttp_template("a.ttp")
    _checkout(monkeypatch, tmp_path)
    with pytest.raises(repo.CustomTemplatesError, match="no 'ttp/' folder"):
        files.list_ttp_templates()


# --- shim client ------------------------------------------------------------------------


def _shim(monkeypatch, handler) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    real = httpx.AsyncClient
    monkeypatch.setattr(
        client_module.httpx,
        "AsyncClient",
        lambda **kw: real(headers=kw["headers"], transport=httpx.MockTransport(respond)),
    )
    monkeypatch.setattr(
        client_module, "validate_outbound_http_url_async", AsyncMock(side_effect=lambda u: u)
    )
    return seen


async def _parse(outputs=("x",)):
    async with TtpShimClient(CREDENTIALS) as client:
        return await client.parse("tpl", list(outputs))


@pytest.mark.asyncio
async def test_client_sends_the_token_and_caps_the_shim_error_text(monkeypatch) -> None:
    long_error = "bad\x1b" + "x" * 2000
    seen = _shim(
        monkeypatch,
        lambda r: httpx.Response(200, json={"results": [{"parsed": None, "error": long_error}]}),
    )

    [result] = await _parse()

    assert seen[0].headers["Authorization"] == f"Bearer {'t' * 40}"
    assert json.loads(seen[0].content) == {"template": "tpl", "outputs": ["x"]}
    assert "\x1b" not in result["error"] and len(result["error"]) < 400


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("response", "kind"),
    [
        (httpx.Response(401), "auth_failed"),
        (httpx.Response(500), "server_error"),
        (httpx.Response(200, text="nope"), "unknown"),
        (httpx.Response(200, json=[1]), "unknown"),
        (httpx.Response(200, json={"results": []}), "unknown"),
        (httpx.Response(200, json={"results": ["x"]}), "unknown"),
    ],
)
async def test_client_refuses_a_bad_answer(monkeypatch, response, kind) -> None:
    _shim(monkeypatch, lambda r: response)

    with pytest.raises(TtpAPIError) as caught:
        await _parse()

    assert caught.value.failure.kind == kind


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "kind"),
    [(httpx.ReadTimeout("slow"), "timeout"), (httpx.ConnectError("connection refused"), "refused")],
)
async def test_client_classifies_transport_problems(monkeypatch, error, kind) -> None:
    def fail(request):
        raise error

    _shim(monkeypatch, fail)

    with pytest.raises(TtpAPIError) as caught:
        await _parse()

    assert caught.value.failure.kind == kind


@pytest.mark.asyncio
async def test_client_needs_a_url() -> None:
    with pytest.raises(TtpValidationError):
        async with TtpShimClient(TtpCredentials(base_url="", token="t")):
            pass


def test_the_token_is_not_in_the_repr() -> None:
    assert "t" * 40 not in repr(CREDENTIALS)


# --- step helper ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "config",
    [
        {"ttp_template": "a.ttp"},
        {"ttp_source_id": "lab"},
        {"ttp_source_id": "lab", "ttp_template": "../a.ttp"},
    ],
)
def test_the_config_needs_a_source_and_a_plain_template_name(config) -> None:
    with pytest.raises(ValueError, match="ttp_"):
        parse_run_command_config(
            {"credential_reference": "x", "commands": ["show run"], "parser": "ttp", **config},
            {},
        )


class _Client:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[list[str]] = []
        self._error = error

    async def parse(self, template, outputs):
        self.calls.append(outputs)
        if self._error:
            raise self._error
        return [{"parsed": {"len": len(o)}, "error": None} for o in outputs]


@pytest.mark.asyncio
async def test_many_commands_are_sent_in_batches(monkeypatch) -> None:
    monkeypatch.setattr(ttp_parse, "_MAX_OUTPUTS", 2)
    monkeypatch.setattr(ttp_parse, "_MAX_BATCH_BYTES", 7)  # "1" is sent as 3 bytes
    client = _Client()

    entries = await ttp_parse.TtpRun(client, "t").parse(
        {"a": "1", "b": "2", "c": "3", "d": "123456", "e": "1"}
    )

    assert client.calls == [["1", "2"], ["3"], ["123456"], ["1"]]
    assert entries["d"] == {"parsed": {"len": 6}, "error": None}


@pytest.mark.asyncio
async def test_a_shim_failure_is_recorded_on_each_command() -> None:
    client = _Client(TtpAPIError("down", code="transport"))

    entries = await ttp_parse.TtpRun(client, "t").parse({"a": "1", "b": "2"})

    assert entries == {c: {"parsed": None, "error": ttp_parse.SHIM_FAILED} for c in ("a", "b")}


@pytest.mark.asyncio
async def test_an_unknown_source_is_a_configuration_error(monkeypatch) -> None:
    service = MagicMock()
    service.return_value.resolve_credentials.side_effect = TtpSourceNotFoundError("lab")
    monkeypatch.setattr(ttp_parse, "TtpSourceConfigService", service)

    with pytest.raises(ValueError, match="step"):
        async with ttp_parse.ttp_run(
            MagicMock(), ttp_parse.TtpConfig("lab", "a.ttp"), step_id="step"
        ):
            pass


@pytest.mark.asyncio
async def test_ttp_run_reads_the_template_and_closes_the_client(monkeypatch, templates) -> None:
    service = MagicMock()
    service.return_value.resolve_credentials.return_value = CREDENTIALS
    monkeypatch.setattr(ttp_parse, "TtpSourceConfigService", service)
    seen = _shim(
        monkeypatch,
        lambda r: httpx.Response(200, json={"results": [{"parsed": [1], "error": None}]}),
    )

    async with ttp_parse.ttp_run(
        MagicMock(), ttp_parse.TtpConfig("lab", "a.ttp"), step_id="s"
    ) as run:
        entries = await run.parse({"show run": "x"})

    assert entries == {"show run": {"parsed": [1], "error": None}}
    assert json.loads(seen[0].content)["template"] == "interface {{ i }}\n"


# --- the two steps ----------------------------------------------------------------------


def _fake_run(client, order: list[str] | None = None):
    @asynccontextmanager
    async def open_run(db, config, *, step_id):
        if order is not None:
            order.append("prepared")
        yield ttp_parse.TtpRun(client, "t")

    return open_run


@pytest.mark.asyncio
async def test_run_command_parses_with_ttp_after_preparing_first() -> None:
    module = run_command.__name__
    order: list[str] = []

    async def send_commands(**kwargs):
        order.append("device")
        assert kwargs["use_textfsm"] is False
        return CommandResult(success=True, command_outputs={"show version": "v1", "show run": ""})

    client = _Client()
    with (
        patch(f"{module}.ttp_run", _fake_run(client, order)),
        patch_object_session(),
        patch_ssh_credential(module),
        patch(f"{module}.NetmikoService") as netmiko,
    ):
        netmiko.return_value.send_commands = send_commands
        outcomes = await call_step(
            run_command.execute,
            STEP_CONFIG,
            make_context([make_device(network_driver="cisco_ios", primary_ip4="10.0.0.1/24")]),
            run=make_run(),
            artifact_service=InMemoryArtifactService(),
        )

    assert order == ["prepared", "device"]
    assert client.calls == [["v1", ""]]  # every command lands in the result, also an empty one
    device = outcomes[0].context.devices["d1"]
    assert list(device.parsed["out"]) == ["show version", "show run"]


@pytest.mark.asyncio
async def test_the_templates_route_gives_names_or_the_reason(templates, monkeypatch) -> None:
    from routers.sources.ttp.ops import templates as route

    assert (await route()).templates == ["a.ttp", "b.txt", "empty.ttp"]
    monkeypatch.setattr(repo, "find_repository", lambda: None)
    answer = await route()
    assert answer.templates == [] and "No Git repository" in answer.problem


@pytest.mark.asyncio
async def test_test_connection_tells_a_wrong_token_from_an_unreachable_shim(monkeypatch) -> None:
    from models.ttp import TtpTestConnectionRequest
    from routers.sources.ttp.ops import test_connection

    config = MagicMock()
    config.resolve_credentials.return_value = CREDENTIALS
    request = TtpTestConnectionRequest(source_id="lab")
    answers = iter(
        [
            httpx.Response(200, json={"ttp_version": "0.10.1"}),
            httpx.Response(401),
            httpx.Response(502),
        ]
    )
    _shim(monkeypatch, lambda r: next(answers))

    ok, rejected, down = [await test_connection(request, config) for _ in range(3)]

    assert ok.success and "0.10.1" in ok.message
    assert not rejected.success and "rejected the token" in rejected.message
    assert not down.success and "not reachable" in down.message


def test_the_template_list_is_not_taken_for_a_source_id(monkeypatch, templates) -> None:
    """Through routing, with both TTP routers as main.py registers them: the CRUD router's
    ``GET /{source_id}`` comes first and must not catch the list."""
    from fastapi.testclient import TestClient

    from core.auth import get_current_user, verify_token
    from core.database import get_db
    from main import app
    from services.auth.rbac_service import RBACService
    from tests.unit._auth_helpers import make_auth_db, make_user, token_payload

    monkeypatch.setattr(RBACService, "has_permission", lambda self, *_a, **_k: True)
    overrides = {
        verify_token: lambda: token_payload(),
        get_current_user: lambda: make_user(),
        get_db: lambda: make_auth_db(),
    }
    monkeypatch.setattr(app, "dependency_overrides", overrides)

    response = TestClient(app).get("/api/sources/ttp/templates/list")

    assert response.status_code == 200
    assert response.json()["templates"] == ["a.ttp", "b.txt", "empty.ttp"]


@pytest.mark.asyncio
async def test_an_output_too_large_for_the_shim_fails_only_itself(monkeypatch) -> None:
    monkeypatch.setattr(ttp_parse, "_MAX_OUTPUT_CHARS", 10)
    client = _Client()

    entries = await ttp_parse.TtpRun(client, "t").parse({"a": "1", "big": "x" * 11, "c": "2"})

    assert client.calls == [["1", "2"]]
    assert entries["big"] == {"parsed": None, "error": ttp_parse.TOO_LARGE}
    assert list(entries) == ["a", "big", "c"] and entries["c"]["error"] is None


@pytest.mark.asyncio
async def test_batches_are_sized_by_the_bytes_that_are_sent(monkeypatch) -> None:
    # a control character is six bytes in JSON, an umlaut two
    monkeypatch.setattr(ttp_parse, "_MAX_BATCH_BYTES", 20)
    monkeypatch.setattr(ttp_parse, "_MAX_OUTPUT_BYTES", 30)
    client = _Client()

    entries = await ttp_parse.TtpRun(client, "t").parse(
        {"a": "\x01\x01\x01", "b": "\u00e4\u00e4", "huge": "\x01" * 6}
    )

    assert client.calls == [["\x01\x01\x01"], ["\u00e4\u00e4"]]
    assert entries["huge"]["error"] == ttp_parse.TOO_LARGE


@pytest.mark.asyncio
async def test_client_refuses_an_answer_that_is_too_big(monkeypatch) -> None:
    monkeypatch.setattr(client_module, "MAX_RESPONSE_BYTES", 50)
    _shim(
        monkeypatch,
        lambda r: httpx.Response(200, json={"results": [{"parsed": "x" * 100, "error": None}]}),
    )

    with pytest.raises(TtpAPIError, match="too large"):
        await _parse()


@pytest.mark.asyncio
async def test_client_drops_a_parsed_value_that_is_too_big(monkeypatch) -> None:
    monkeypatch.setattr(client_module, "MAX_PARSED_BYTES", 50)
    answer = {"results": [{"parsed": ["x" * 100], "error": None}, {"parsed": [1], "error": None}]}
    _shim(monkeypatch, lambda r: httpx.Response(200, json=answer))

    big, small = await _parse(("a", "b"))

    assert big == {"parsed": None, "error": client_module.RESULT_TOO_LARGE}
    assert small == {"parsed": [1], "error": None}

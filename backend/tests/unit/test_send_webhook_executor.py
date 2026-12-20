"""send-webhook: request building, URL policy, auth, outcomes (httpx.MockTransport, no network)."""

from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from core.safe_urls import UnsafeURLError
from services.credentials.secrets import CredentialUnusableError, GenericSecret
from tests.unit._step_helpers import call_step, make_context, make_device, make_run
from workflow_steps.send_webhook import executor, request_builder, transport

_REAL_CLIENT = httpx.AsyncClient
_BASE = {"url": "https://hooks.example.com/notify", "body": '{"d": "{device.name}"}'}


class Wire:
    """Captures requests and answers with a canned status or exception."""

    def __init__(self, status: int = 200, body: str = "ok", error: Exception | None = None):
        self.requests: list[httpx.Request] = []
        self._status, self._body, self._error = status, body, error

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self._error:
            raise self._error
        return httpx.Response(self._status, text=self._body)


@contextmanager
def _wire(wire: Wire, *, validate: Any = None, manager: Any = None):
    def factory(*, verify_ssl: bool) -> httpx.AsyncClient:
        return _REAL_CLIENT(transport=httpx.MockTransport(wire.handler), follow_redirects=False)

    with (
        patch.object(transport, "build_client", factory),
        patch.object(executor, "validate_destination", validate or AsyncMock()),
        patch.object(executor, "require_session", return_value=MagicMock()),
        patch.object(executor, "CredentialManager", manager or MagicMock()),
    ):
        yield


def _ctx(*names: str):
    return make_context([make_device(n, name=n, primary_ip4="10.0.0.1") for n in names])


async def _run(config: dict, context=None, **kw):
    return await call_step(executor.execute, config, context or _ctx("r1"), **kw)


@pytest.mark.asyncio
async def test_posts_json_with_device_placeholders_and_default_content_type() -> None:
    wire = Wire()
    with _wire(wire):
        outcomes = await _run({**_BASE, "headers": [{"name": "X-Dev", "value": "{device.name}"}]})
    request = wire.requests[0]
    assert outcomes[0].name == "success"
    assert request.method == "POST"
    assert request.headers["x-dev"] == "r1"
    assert request.headers["content-type"] == "application/json"
    assert json.loads(request.content) == {"d": "r1"}


@pytest.mark.asyncio
async def test_json_values_are_escaped_so_a_name_cannot_break_the_body() -> None:
    wire = Wire()
    context = make_context([make_device("d1", name='evil", "x": "y')])
    with _wire(wire):
        await _run(_BASE, context)
    assert json.loads(wire.requests[0].content) == {"d": 'evil", "x": "y'}


@pytest.mark.asyncio
async def test_url_values_are_percent_encoded_and_host_placeholders_refused() -> None:
    wire = Wire()
    context = make_context([make_device("d1", name="a b/../c")])
    with _wire(wire):
        await _run({"url": "https://h.example.com/x?n={device.name}", "body_type": "none"}, context)
        assert wire.requests[0].url.query == b"n=a%20b%2F..%2Fc"
        with pytest.raises(ValueError, match="after the host"):
            await _run({"url": "https://{device.name}.example.com/x"})
        with pytest.raises(ValueError, match="after the host"):
            await _run({"url": "https://h.example.com@{custom.h}/x"})


@pytest.mark.asyncio
async def test_header_value_with_line_break_is_refused() -> None:
    context = make_context([make_device("d1", name="a\r\nX-Evil: 1")])
    with _wire(Wire()), pytest.raises(ValueError, match="single line"):
        await _run({**_BASE, "headers": [{"name": "X-Dev", "value": "{device.name}"}]}, context)


@pytest.mark.parametrize("name", ["Host", "content-length", "Bad Name", "Authorization"])
@pytest.mark.asyncio
async def test_forbidden_or_invalid_headers_are_refused(name: str) -> None:
    config = {
        **_BASE,
        "auth_type": "bearer",
        "credential_reference": "c",
        "headers": [{"name": name, "value": "x"}],
    }
    with pytest.raises(ValueError):
        await _run(config)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 401, 404, 429, 500])
async def test_non_2xx_is_a_failure_with_status(status: int) -> None:
    wire = Wire(status=status, body="denied")
    with _wire(wire):
        outcomes = await _run(_BASE)
    assert outcomes[0].name == "failure"
    assert outcomes[0].failure.http_status == status
    assert "denied" not in (outcomes[0].summary or "")


@pytest.mark.asyncio
async def test_redirect_is_not_followed() -> None:
    wire = Wire(status=302)
    with _wire(wire):
        outcomes = await _run(_BASE)
    assert len(wire.requests) == 1
    assert outcomes[0].name == "failure"


@pytest.mark.asyncio
async def test_timeout_and_connect_errors_are_failures() -> None:
    for error, kind in ((httpx.ReadTimeout("t"), "timeout"), (httpx.ConnectError("no"), "refused")):
        with _wire(Wire(error=error)):
            outcomes = await _run(_BASE)
        assert outcomes[0].name == "failure"
        assert outcomes[0].failure.kind == kind


@pytest.mark.asyncio
async def test_destination_refusal_fails_the_step() -> None:
    validate = AsyncMock(side_effect=UnsafeURLError("loopback"))
    wire = Wire()
    with _wire(wire, validate=validate), pytest.raises(ValueError, match="refused"):
        await _run(_BASE)
    assert wire.requests == []


@pytest.mark.asyncio
async def test_bearer_uses_token_credential_and_requires_vetted_transport() -> None:
    manager = MagicMock()
    manager.return_value.token.return_value = "tok-123"
    validate = AsyncMock()
    wire = Wire()
    with _wire(wire, validate=validate, manager=manager):
        await _run(
            {**_BASE, "auth_type": "bearer", "credential_reference": "hook"},
            run=make_run(triggered_by_id=9),
        )
    assert wire.requests[0].headers["authorization"] == "Bearer tok-123"
    assert validate.await_args.kwargs["authenticated"] is True
    assert manager.call_args.kwargs["acting_user_id"] == 9


@pytest.mark.asyncio
async def test_basic_uses_generic_only_and_api_key_uses_named_header() -> None:
    manager = MagicMock()
    manager.return_value.generic_only.return_value = GenericSecret("u", "p")
    manager.return_value.token.return_value = "k"
    wire = Wire()
    with _wire(wire, manager=manager):
        await _run({**_BASE, "auth_type": "basic", "credential_reference": "c"})
        await _run(
            {
                **_BASE,
                "auth_type": "header",
                "credential_reference": "c",
                "auth_header_name": "X-Key",
            }
        )
    assert wire.requests[0].headers["authorization"] == "Basic dTpw"
    assert wire.requests[1].headers["x-key"] == "k"
    manager.return_value.generic_only.assert_called_once()


@pytest.mark.asyncio
async def test_unusable_credential_fails_before_sending() -> None:
    manager = MagicMock()
    manager.return_value.token.side_effect = CredentialUnusableError("must be type 'token'")
    wire = Wire()
    with _wire(wire, manager=manager), pytest.raises(ValueError, match="token"):
        await _run({**_BASE, "auth_type": "bearer", "credential_reference": "ssh-cred"})
    assert wire.requests == []


@pytest.mark.asyncio
async def test_secret_never_reaches_summary_logs_or_record(
    caplog: pytest.LogCaptureFixture,
) -> None:
    manager = MagicMock()
    manager.return_value.token.return_value = "SUPERSECRETTOKEN"
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.WARNING, logger="httpx")  # the app mutes it (core/muted_loggers.py)
    with _wire(Wire(status=500), manager=manager):
        outcomes = await _run(
            {
                **_BASE,
                "url": "https://h.example.com/p?q=1",
                "auth_type": "bearer",
                "credential_reference": "c",
            }
        )
    dumped = outcomes[0].model_dump_json() + caplog.text
    assert "SUPERSECRETTOKEN" not in dumped
    assert "q=1" not in dumped
    record = next(iter(outcomes[0].context.devices.values())).requests["node-1"][0]
    assert record.request["headers"]["Authorization"] == "***"
    assert record.endpoint == "/p"


@pytest.mark.asyncio
async def test_per_run_sends_once_per_device_mode_sends_each_and_caps() -> None:
    wire = Wire()
    with _wire(wire):
        await _run(_BASE, _ctx("a", "b", "c"))
        assert len(wire.requests) == 1
        wire.requests.clear()
        await _run({**_BASE, "per_device": True}, _ctx("a", "b", "c"))
        assert [json.loads(r.content)["d"] for r in wire.requests] == ["a", "b", "c"]
        wire.requests.clear()
        names = [f"d{i}" for i in range(60)]
        outcomes = await _run({**_BASE, "per_device": True}, _ctx(*names))
    assert len(wire.requests) == request_builder.MAX_DEVICE_REQUESTS
    # Devices past the cap got nothing: the notification is incomplete, so the step fails.
    assert outcomes[0].name == "failure"
    assert "10 device(s) beyond the cap" in outcomes[0].summary
    assert outcomes[0].failure is not None


@pytest.mark.asyncio
async def test_run_level_placeholders_need_no_device() -> None:
    wire = Wire()
    with _wire(wire):
        outcomes = await _run(
            {"url": "https://h.example.com/x", "body": '{"n": {device_count}}'}, make_context()
        )
    assert outcomes[0].name == "success"
    assert json.loads(wire.requests[0].content) == {"n": 0}


@pytest.mark.asyncio
async def test_device_placeholder_with_no_devices_skips_without_lookup() -> None:
    wire = Wire()
    with _wire(wire), patch.object(executor, "require_session", side_effect=AssertionError):
        outcomes = await _run(
            {**_BASE, "auth_type": "bearer", "credential_reference": "c"}, make_context()
        )
    assert outcomes[0].name == "success" and "skipped" in outcomes[0].summary
    assert wire.requests == []


@pytest.mark.asyncio
async def test_invalid_rendered_json_and_get_without_body() -> None:
    wire = Wire()
    with _wire(wire):
        with pytest.raises(ValueError, match="valid JSON"):
            await _run({"url": "https://h.example.com/x", "body": "not json {device.name}"})
        await _run({"url": "https://h.example.com/x", "method": "get", "body_type": "none"})
    assert wire.requests[0].method == "GET" and wire.requests[0].content == b""


@pytest.mark.parametrize(
    "config",
    [
        {},
        {"url": "ftp://x/y"},
        {"url": "https://x/y", "method": "TRACE"},
        {"url": "https://x/y", "auth_type": "bearer"},
        {"url": "https://x/y", "timeout_seconds": 0},
        {"url": "https://x/y", "per_device": "maybe"},
        {"url": "https://x/y", "body": "x" * (256 * 1024 + 1)},
        {
            "url": "https://x/y",
            "headers": [{"name": "A", "value": "1"}, {"name": "a", "value": "2"}],
        },
    ],
)
def test_bad_config_raises(config: dict) -> None:
    with pytest.raises(ValueError):
        request_builder.parse_webhook_config(config)


@pytest.mark.asyncio
async def test_form_body_is_urlencoded_and_validate_destination_policy() -> None:
    wire = Wire()
    context = make_context([make_device("d1", name="a&b=c")])
    with _wire(wire):
        await _run(
            {
                "url": "https://h.example.com/x",
                "body_type": "form",
                "body": "name={device.name}\nk=v",
            },
            context,
        )
    assert wire.requests[0].content == b"name=a%26b%3Dc&k=v"
    assert wire.requests[0].headers["content-type"] == "application/x-www-form-urlencoded"


@pytest.mark.asyncio
async def test_validate_destination_rules() -> None:
    with (
        patch.object(transport, "validate_source_transport_async", AsyncMock()) as strict,
        patch.object(transport, "validate_outbound_http_url_async", AsyncMock()) as plain,
    ):
        await transport.validate_destination("https://x", authenticated=True, verify_ssl=True)
        strict.assert_awaited_once()
        await transport.validate_destination("https://x", authenticated=False, verify_ssl=True)
        plain.assert_awaited_once()
        with (
            patch.object(transport.app_settings, "environment", "production"),
            pytest.raises(UnsafeURLError),
        ):
            await transport.validate_destination("https://x", authenticated=False, verify_ssl=False)


@pytest.mark.asyncio
async def test_custom_api_key_header_name_is_masked_in_the_record() -> None:
    manager = MagicMock()
    manager.return_value.token.return_value = "short"  # too short to be registered for redaction
    with _wire(Wire(), manager=manager):
        outcomes = await _run(
            {
                **_BASE,
                "auth_type": "header",
                "credential_reference": "c",
                "auth_header_name": "X-Hook",
            }
        )
    record = next(iter(outcomes[0].context.devices.values())).requests["node-1"][0]
    assert record.request["headers"]["X-Hook"] == "***"


@pytest.mark.asyncio
@pytest.mark.parametrize("auth_type", ["none", "basic", "bearer", "header"])
@pytest.mark.parametrize("name", ["Authorization", "authorization", "Proxy-Authorization"])
async def test_a_typed_in_credential_header_is_refused_in_every_auth_mode(
    auth_type: str, name: str
) -> None:
    config = {
        **_BASE,
        "auth_type": auth_type,
        "credential_reference": "c",
        "headers": [{"name": name, "value": "Bearer typed-in"}],
    }
    with pytest.raises(ValueError, match="cannot be set"):
        await _run(config)


@pytest.mark.asyncio
async def test_a_stored_secret_with_a_line_break_is_refused() -> None:
    manager = MagicMock()
    manager.return_value.token.return_value = "tok\r\nX-Evil: 1"
    wire = Wire()
    with _wire(wire, manager=manager), pytest.raises(ValueError, match="single line"):
        await _run({**_BASE, "auth_type": "bearer", "credential_reference": "c"})
    assert wire.requests == []


@pytest.mark.asyncio
async def test_invalid_url_is_a_failure_outcome_not_a_crash() -> None:
    result = await transport.send_request(
        "GET",
        request_builder.WebhookRequest(url="https://example.com\t/x", headers={}, content=None),
        timeout_seconds=1,
        verify_ssl=True,
    )
    assert result.ok is False and result.failure.kind == "bad_request"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/a b",
        "https://example.com/\tx",
        "https://127.0.0.1/x",
        "https://169.254.169.254/latest",
        "https://user:pw@example.com/x",
        "ftp://example.com/x",
    ],
)
def test_the_static_url_policy_is_applied_when_the_config_is_parsed(url: str) -> None:
    with patch("core.safe_urls.settings") as policy, pytest.raises(ValueError):
        policy.allow_loopback_source_urls = False
        policy.environment = "production"
        request_builder.parse_webhook_config({"url": url})


def test_an_authenticated_url_must_be_https_outside_development() -> None:
    config = {"url": "http://example.com/x", "auth_type": "bearer", "credential_reference": "c"}
    with patch("core.safe_urls.settings") as settings:
        settings.environment = "production"
        with pytest.raises(ValueError, match="https"):
            request_builder.parse_webhook_config(config)


@pytest.mark.asyncio
async def test_a_single_request_without_devices_reports_its_status_in_the_summary() -> None:
    with _wire(Wire(status=204)):
        outcomes = await _run(
            {"url": "https://h.example.com/x", "body_type": "none"}, make_context()
        )
    assert outcomes[0].name == "success"
    assert "status 204" in outcomes[0].summary

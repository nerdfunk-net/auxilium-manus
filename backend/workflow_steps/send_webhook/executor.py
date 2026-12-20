"""Executor for the send-webhook step.

Sends a freely configured HTTP request (method, URL, optional authentication, headers, body) to
an author-chosen URL; every part supports ``{path.to.value}`` placeholders (plus ``{devices}``,
``{device_count}``, ``{run_summary}``). By default one request per run (device placeholders
resolve against the first device); ``per_device`` sends one request per device (at most
``MAX_DEVICE_REQUESTS``).

Because the destination is the author's choice: the URL goes through the outbound URL policy
(no loopback / link-local / metadata, DNS-checked), redirects are never followed (a credential
cannot be bounced to another host), placeholders cannot reach the host part, credentials come
only from the vault by name (``token`` for bearer / API key, ``generic`` for basic; never an
``ssh`` credential) and a credential requires https with verified TLS outside development.

Outcomes: ``success`` when every request answered 2xx, else ``failure`` (context unchanged except
the run-view request records). Summaries and logs carry method, host, status and counts only,
never the query string, headers, body or response text. Bad configuration raises ``ValueError``.
"""

from __future__ import annotations

import base64
import logging
from typing import TYPE_CHECKING, Any, NamedTuple

from core.models.runs import WorkflowRun
from core.safe_urls import UnsafeURLError
from models.failure import FailureInfo
from models.workflow_context import DeviceContext, StepOutcome, WorkflowContext
from services.artifacts import ArtifactService
from services.credentials.manager import CredentialManager
from services.credentials.secrets import CredentialLookupError, CredentialUnusableError
from workflow_steps.common.failure_records import INVALID_INPUT
from workflow_steps.common.request_record import append_request_record
from workflow_steps.common.run_session import require_session
from workflow_steps.send_webhook.request_builder import (
    MAX_DEVICE_REQUESTS,
    STEP_ID,
    WebhookRequest,
    WebhookSettings,
    needs_device,
    parse_webhook_config,
    render_request,
)
from workflow_steps.send_webhook.transport import (
    WebhookResult,
    endpoint_label,
    send_request,
    validate_destination,
)

if TYPE_CHECKING:
    from services.network.netmiko.session_pool import DeviceSessionPool

logger = logging.getLogger(__name__)

_MASK = "***"
_SECRET_HEADER_PARTS = ("auth", "token", "key", "secret", "cookie", "password")
_RECORD_BODY_LIMIT = 2048


def _auth_headers(settings: WebhookSettings, run: WorkflowRun) -> dict[str, str]:
    """The authentication header of the configured mode (resolved from the vault by name)."""
    if settings.auth_type == "none":
        return {}
    headers = _resolve_auth(settings, run)
    for value in headers.values():
        _single_line(value)
    return headers


def _single_line(value: str) -> None:
    """A stored secret that holds a line break would split or inject headers."""
    if "\r" in value or "\n" in value or "\x00" in value:
        raise ValueError(f"{STEP_ID}: the stored credential value must be a single line")


def _resolve_auth(settings: WebhookSettings, run: WorkflowRun) -> dict[str, str]:
    manager = CredentialManager(require_session(run, STEP_ID), acting_user_id=run.triggered_by_id)
    try:
        if settings.auth_type == "basic":
            secret = manager.generic_only(settings.credential_reference)
            _single_line(secret.username + secret.password)
            raw = f"{secret.username}:{secret.password}".encode()
            return {"Authorization": "Basic " + base64.b64encode(raw).decode("ascii")}
        token = manager.token(settings.credential_reference)
    except (CredentialLookupError, CredentialUnusableError) as exc:
        raise ValueError(f"{STEP_ID}: {exc}") from exc
    if settings.auth_type == "bearer":
        return {"Authorization": f"Bearer {token}"}
    return {settings.auth_header_name: token}


def _masked_headers(headers: dict[str, str], credential_headers: frozenset[str]) -> dict[str, str]:
    """Mask the headers that carry the credential (whatever the author named the API-key header)
    and, as a second net, any header whose name looks like a secret."""
    return {
        name: _MASK
        if name.lower() in credential_headers
        or any(part in name.lower() for part in _SECRET_HEADER_PARTS)
        else value
        for name, value in headers.items()
    }


def _record(
    device: DeviceContext,
    *,
    node_id: str,
    method: str,
    request: WebhookRequest,
    auth: dict[str, str],
    result: WebhookResult,
) -> DeviceContext:
    host, path = endpoint_label(request.url)
    body = (request.content or b"")[:_RECORD_BODY_LIMIT].decode("utf-8", errors="replace")
    return append_request_record(
        device,
        node_id=node_id,
        target=host,
        method=method,
        endpoint=path,
        request={
            "headers": _masked_headers(
                {**request.headers, **auth}, frozenset(name.lower() for name in auth)
            ),
            "body": body,
        },
        response={"status": result.status, "body": result.excerpt},
        ok=result.ok,
    )


async def _send_one(
    settings: WebhookSettings,
    request: WebhookRequest,
    auth: dict[str, str],
) -> WebhookResult:
    await validate_destination(
        request.url, authenticated=bool(auth), verify_ssl=settings.verify_ssl
    )
    headers = {**request.headers, **auth}
    return await send_request(
        settings.method,
        WebhookRequest(url=request.url, headers=headers, content=request.content),
        timeout_seconds=settings.timeout_seconds,
        verify_ssl=settings.verify_ssl,
    )


def _targets(settings: WebhookSettings, context: WorkflowContext) -> list[DeviceContext | None]:
    devices = list(context.devices.values())
    if settings.per_device:
        return list(devices[:MAX_DEVICE_REQUESTS])
    return [devices[0] if devices else None]


class SendResult(NamedTuple):
    devices: dict[str, DeviceContext]
    failed: int
    first_failure: FailureInfo | None
    statuses: tuple[int | None, ...]


def _summary(settings: WebhookSettings, result: SendResult, host: str, skipped: int) -> str:
    sent = len(result.statuses)
    text = f"{settings.method} {host}: {sent - result.failed}/{sent} request(s) succeeded"
    if sent == 1:
        # The only trace of a request that had no device to carry a run-view record.
        text += f" (status {result.statuses[0] or 'none'})"
    if skipped:
        text += f"; {skipped} device(s) beyond the cap of {MAX_DEVICE_REQUESTS} got no request"
    return text


async def _send_all(
    settings: WebhookSettings,
    context: WorkflowContext,
    node_id: str,
    targets: list[DeviceContext | None],
    requests: list[WebhookRequest],
    auth: dict[str, str],
) -> SendResult:
    """Send the requests in order: devices with records, failure count, first cause, statuses."""

    devices = dict(context.devices)
    failed = 0
    first_failure: FailureInfo | None = None
    statuses: list[int | None] = []
    for device, request in zip(targets, requests, strict=True):
        try:
            result = await _send_one(settings, request, auth)
        except UnsafeURLError as exc:
            raise ValueError(f"{STEP_ID}: destination refused: {exc}") from exc
        statuses.append(result.status)
        failed += 0 if result.ok else 1
        first_failure = first_failure or result.failure
        if device is not None:
            devices[device.id] = _record(
                devices[device.id],
                node_id=node_id,
                method=settings.method,
                request=request,
                auth=auth,
                result=result,
            )
        logger.info(
            "%s request node_id=%s run_id=%s host=%s status=%s ok=%s",
            STEP_ID,
            node_id,
            context.run_id,
            endpoint_label(request.url)[0],
            result.status,
            result.ok,
        )
    return SendResult(devices, failed, first_failure, tuple(statuses))


def _outcome(
    settings: WebhookSettings,
    context: WorkflowContext,
    requests: list[WebhookRequest],
    node_id: str,
    results: SendResult,
) -> StepOutcome:
    devices, failed, first_failure, _ = results
    # Devices past the cap got no request: the notification is incomplete, so that is a failure.
    capped = len(context.devices) - len(requests) if settings.per_device else 0
    summary = _summary(settings, results, endpoint_label(requests[0].url)[0], capped)
    if capped:
        failed += 1
        first_failure = first_failure or INVALID_INPUT
    logger.info(
        "%s finished node_id=%s run_id=%s failed=%d", STEP_ID, node_id, context.run_id, failed
    )
    return StepOutcome(
        name="failure" if failed else "success",
        context=context.model_copy(update={"devices": devices}),
        summary=summary,
        failure=first_failure if failed else None,
    )


async def execute(
    *,
    config: dict[str, Any],
    context: WorkflowContext,
    run: WorkflowRun,
    artifact_service: ArtifactService,
    node_id: str,
    device_sessions: DeviceSessionPool,
) -> list[StepOutcome]:
    del artifact_service, device_sessions

    settings = parse_webhook_config(config)
    targets = _targets(settings, context)
    if (settings.per_device and not targets) or (
        not context.devices and needs_device(settings, context)
    ):
        logger.info(
            "%s skipped node_id=%s run_id=%s: no devices to report",
            STEP_ID,
            node_id,
            context.run_id,
        )
        return [
            StepOutcome(name="success", context=context, summary="skipped: no devices to report")
        ]

    requests = [render_request(settings, context, device) for device in targets]
    auth = _auth_headers(settings, run)
    logger.info(
        "%s started run_id=%s node_id=%s method=%s requests=%d",
        STEP_ID,
        context.run_id,
        node_id,
        settings.method,
        len(requests),
    )

    results = await _send_all(settings, context, node_id, targets, requests, auth)

    return [_outcome(settings, context, requests, node_id, results)]

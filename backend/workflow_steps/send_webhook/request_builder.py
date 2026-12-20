"""Config parsing and request rendering of the send-webhook step.

The author chooses the destination, so every value that reaches the wire is checked here:
placeholders are never allowed in the host part of the URL, substituted values are escaped for
the place they land in (URL component, JSON string, form value), header values may not contain
line breaks, and the headers the HTTP client or the auth mode own cannot be set.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlsplit

from core.safe_urls import (
    UnsafeURLError,
    validate_outbound_http_url,
    validate_source_transport,
)
from models.workflow_context import DeviceContext, WorkflowContext
from workflow_steps.common.run_message_template import render_for_device
from workflow_steps.common.step_flags import parse_bool_flag, parse_int_flag, require_text
from workflow_steps.send_webhook.config import get_config

STEP_ID = "send-webhook"
_DEFAULTS = get_config()
METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})
AUTH_TYPES = frozenset({"none", "basic", "bearer", "header"})
BODY_TYPES = frozenset({"none", "json", "text", "form"})
MAX_HEADERS = 30
MAX_BODY_BYTES = 256 * 1024
MAX_DEVICE_REQUESTS = 50
_HEADER_NAME = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$")
# Owned by the HTTP client or by the auth mode: setting them would break framing or smuggle auth.
_FORBIDDEN_HEADERS = frozenset(
    {"host", "content-length", "transfer-encoding", "connection", "upgrade", "te", "trailer"}
)
# Credentials come from Settings -> Credentials only, so a typed-in secret header is refused even
# when no authentication is configured.
_CREDENTIAL_HEADERS = frozenset({"authorization", "proxy-authorization"})
_CONTENT_TYPES = {
    "json": "application/json",
    "text": "text/plain; charset=utf-8",
    "form": "application/x-www-form-urlencoded",
}


@dataclass(frozen=True)
class WebhookSettings:
    url: str
    method: str
    auth_type: str
    credential_reference: str
    auth_header_name: str
    headers: tuple[tuple[str, str], ...]
    body_type: str
    body: str
    per_device: bool
    timeout_seconds: int
    verify_ssl: bool


@dataclass(frozen=True)
class WebhookRequest:
    url: str
    headers: dict[str, str]
    content: bytes | None


def _check_header_name(name: str, *, reserved: frozenset[str]) -> str:
    if not _HEADER_NAME.match(name):
        raise ValueError(f"{STEP_ID}: '{name}' is not a valid header name")
    lowered = name.lower()
    if lowered in _FORBIDDEN_HEADERS or lowered in reserved:
        hint = " (use auth_type and a stored credential)" if lowered in _CREDENTIAL_HEADERS else ""
        raise ValueError(f"{STEP_ID}: header '{name}' cannot be set{hint}")
    return name


def _parse_headers(raw: Any, *, reserved: frozenset[str]) -> tuple[tuple[str, str], ...]:
    if raw in (None, ""):
        return ()
    if not isinstance(raw, list) or len(raw) > MAX_HEADERS:
        raise ValueError(f"{STEP_ID}: headers must be a list of at most {MAX_HEADERS} entries")
    seen: set[str] = set()
    parsed: list[tuple[str, str]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise ValueError(f"{STEP_ID}: every header needs a name and a value")
        name = str(entry.get("name") or "").strip()
        if not name and not str(entry.get("value") or "").strip():
            continue  # an empty row of the editor
        _check_header_name(name, reserved=reserved)
        if name.lower() in seen:
            raise ValueError(f"{STEP_ID}: header '{name}' is listed twice")
        seen.add(name.lower())
        parsed.append((name, str(entry.get("value") or "")))
    return tuple(parsed)


def _choice(config: dict[str, Any], key: str, allowed: frozenset[str], default: str) -> str:
    value = str(config.get(key) or default).strip()
    value = value.upper() if key == "method" else value.lower()
    if value not in allowed:
        raise ValueError(f"{STEP_ID}: {key} must be one of {', '.join(sorted(allowed))}")
    return value


def _validate_url_template(url: str, *, authenticated: bool, verify_ssl: bool) -> None:
    if any(ord(char) <= 32 or ord(char) == 127 for char in url):
        raise ValueError(f"{STEP_ID}: url must not contain spaces or control characters")
    scheme_end = url.find("://")
    if scheme_end < 0 or url[:scheme_end].lower() not in ("http", "https"):
        raise ValueError(f"{STEP_ID}: url must start with http:// or https://")
    authority = re.split(r"[/?#]", url[scheme_end + 3 :], maxsplit=1)[0]
    if "{" in authority or "}" in authority:
        raise ValueError(
            f"{STEP_ID}: placeholders are allowed only after the host in url, "
            "never in the scheme or host"
        )
    # The static part of the outbound policy (scheme, userinfo, literal loopback / link-local
    # host, https for a credential outside development). DNS is checked when the request is sent.
    try:
        if authenticated:
            validate_source_transport(url, verify_ssl=verify_ssl, resolve_dns=False)
        else:
            validate_outbound_http_url(url, resolve_dns=False)
    except UnsafeURLError as exc:
        raise ValueError(f"{STEP_ID}: url refused: {exc}") from exc


def parse_webhook_config(config: dict[str, Any]) -> WebhookSettings:
    """Validate the node config; raises ``ValueError`` naming the step and the key."""
    url = require_text(config, "url", step_id=STEP_ID)
    auth_type = _choice(config, "auth_type", AUTH_TYPES, _DEFAULTS["auth_type"])
    reference = str(config.get("credential_reference") or "").strip()
    if auth_type != "none" and not reference:
        raise ValueError(f"{STEP_ID}: credential_reference is required for auth_type {auth_type}")
    auth_header = str(config.get("auth_header_name") or _DEFAULTS["auth_header_name"]).strip()
    reserved = set(_CREDENTIAL_HEADERS)
    if auth_type == "header":
        _check_header_name(auth_header, reserved=_CREDENTIAL_HEADERS)
        reserved.add(auth_header.lower())
    verify_ssl = parse_bool_flag(
        config, "verify_ssl", default=_DEFAULTS["verify_ssl"], step_id=STEP_ID
    )
    _validate_url_template(url, authenticated=auth_type != "none", verify_ssl=verify_ssl)
    body_type = _choice(config, "body_type", BODY_TYPES, _DEFAULTS["body_type"])
    body = str(config.get("body") or "")
    if len(body.encode()) > MAX_BODY_BYTES:
        raise ValueError(f"{STEP_ID}: body is larger than {MAX_BODY_BYTES // 1024} KiB")
    return WebhookSettings(
        url=url,
        method=_choice(config, "method", METHODS, _DEFAULTS["method"]),
        auth_type=auth_type,
        credential_reference=reference,
        auth_header_name=auth_header,
        headers=_parse_headers(config.get("headers"), reserved=frozenset(reserved)),
        body_type=body_type,
        body=body if body_type != "none" else "",
        per_device=parse_bool_flag(
            config, "per_device", default=_DEFAULTS["per_device"], step_id=STEP_ID
        ),
        timeout_seconds=parse_int_flag(
            config,
            "timeout_seconds",
            default=_DEFAULTS["timeout_seconds"],
            minimum=1,
            maximum=60,
            step_id=STEP_ID,
        ),
        verify_ssl=verify_ssl,
    )


def _url_escape(value: str) -> str:
    return quote(value, safe="")


def _json_escape(value: str) -> str:
    return json.dumps(value)[1:-1]


def _no_line_breaks(label: str, value: str) -> str:
    if "\r" in value or "\n" in value:
        raise ValueError(f"{STEP_ID}: {label} must be a single line")
    return value


def _render_body(settings: WebhookSettings, context: WorkflowContext, device: DeviceContext | None):
    """The rendered body text, ``""`` for none, or ``None`` when it needs a missing device."""
    transform = {"json": _json_escape, "form": _url_escape}.get(settings.body_type)
    rendered = render_for_device(settings.body, context, device, value_transform=transform)
    if rendered is not None and settings.body_type == "json" and rendered.strip():
        try:
            json.loads(rendered)
        except ValueError as exc:
            raise ValueError(f"{STEP_ID}: the rendered body is not valid JSON") from exc
    if rendered is not None and settings.body_type == "form":
        rendered = "&".join(line.strip() for line in rendered.splitlines() if line.strip())
    return rendered


def needs_device(settings: WebhookSettings, context: WorkflowContext) -> bool:
    """Whether any templated text uses a device placeholder (render against no device fails)."""
    texts = [settings.url, settings.body, *(value for _, value in settings.headers)]
    return any(render_for_device(text, context, None) is None for text in texts)


def render_request(
    settings: WebhookSettings, context: WorkflowContext, device: DeviceContext | None
) -> WebhookRequest:
    """Render URL, header values and body for ``device`` (``None``: nothing device-specific)."""
    url = render_for_device(settings.url, context, device, value_transform=_url_escape)
    body = _render_body(settings, context, device)
    headers: dict[str, str] = {}
    for name, template in settings.headers:
        value = render_for_device(template, context, device)
        headers[name] = _no_line_breaks(f"header '{name}'", (value or "").strip())
    if url is None or body is None:
        raise ValueError(f"{STEP_ID}: a placeholder needs a device but none is available")
    _no_line_breaks("url", url)
    if urlsplit(url).scheme not in ("http", "https"):
        raise ValueError(f"{STEP_ID}: url must start with http:// or https://")
    content = body.encode() if body.strip() else None
    if content is not None and len(content) > MAX_BODY_BYTES:
        raise ValueError(
            f"{STEP_ID}: the rendered body is larger than {MAX_BODY_BYTES // 1024} KiB"
        )
    if content is not None and not any(n.lower() == "content-type" for n in headers):
        headers["Content-Type"] = _CONTENT_TYPES[settings.body_type]
    return WebhookRequest(url=url, headers=headers, content=content)

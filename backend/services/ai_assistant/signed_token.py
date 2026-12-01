"""The one signing scheme of the Ask the Net confirmation tokens (doc/AI_TOOL_CHAIN.md §13.2, H11).

A proposal card carries a token that says exactly what the user's click may do: the device command,
the released workflow run or the report. Each purpose keeps its own payload, its own size limit
and its own error class (``device_token``, ``workflow_run_token``, ``report_run_token``); the
scheme they share lives here:

- the body is the payload as sorted, compact JSON, base64url-encoded;
- the token is ``<body>.<signature>``, the signature the base64url HMAC-SHA256 of the body;
- the HMAC key is SHA-256 of the purpose's key context followed by the application secret, so a
  token of one purpose never verifies as another (``test_ai_exec_tokens.py``);
- the signature is compared in constant time **before** the payload is read;
- every token binds the user and expires after ``TOKEN_TTL_SECONDS``;
- no token is issued longer than its verifier accepts (``TokenTooLargeError``), so a card never
  carries a token its click would refuse (AT9a-03).

Callers raise their own error class and never say why a token was refused.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import time
from typing import Any

from core.config import settings

TOKEN_TTL_SECONDS = 600


class TokenTooLargeError(Exception):
    """The payload signs to a token longer than the purpose's verifier accepts."""


def sign(key_context: bytes, body: bytes) -> bytes:
    """The HMAC-SHA256 of ``body`` under the purpose's key."""
    key = hashlib.sha256(key_context + settings.secret_key.encode("utf-8")).digest()
    return hmac.new(key, body, hashlib.sha256).digest()


def expiry(now: float | None = None) -> float:
    """When a token issued ``now`` (Unix seconds, default the current time) expires."""
    return (time.time() if now is None else now) + TOKEN_TTL_SECONDS


def issue(key_context: bytes, payload: dict[str, Any], *, max_chars: int) -> str:
    """The signed token for ``payload``; ``TokenTooLargeError`` above ``max_chars``."""
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    encoded = base64.urlsafe_b64encode(body).decode("ascii")
    signature = base64.urlsafe_b64encode(sign(key_context, encoded.encode("ascii"))).decode("ascii")
    token = f"{encoded}.{signature}"
    if len(token) > max_chars:
        raise TokenTooLargeError
    return token


def verify(key_context: bytes, token: object, *, max_chars: int, error: type[Exception]) -> Any:
    """The decoded payload of a token signed with ``key_context``, or ``error``.

    The payload is only decoded once the signature matches; mapping it (and checking user and
    expiry with ``check_holder``) is the caller's.
    """
    if not isinstance(token, str) or len(token) > max_chars or token.count(".") != 1:
        raise error
    encoded, signature = token.split(".")
    try:
        given = base64.urlsafe_b64decode(signature.encode("ascii"))
    except (binascii.Error, UnicodeEncodeError) as exc:
        raise error from exc
    if not hmac.compare_digest(given, sign(key_context, encoded.encode("ascii", "replace"))):
        raise error
    try:
        return json.loads(base64.urlsafe_b64decode(encoded.encode("ascii")))
    except (binascii.Error, ValueError) as exc:
        raise error from exc


def check_holder(
    *,
    token_user_id: int,
    expires_at: float,
    user_id: int,
    now: float | None,
    error: type[Exception],
) -> None:
    """Raise ``error`` unless the token is ``user_id``'s and has not expired."""
    if token_user_id != user_id or (time.time() if now is None else now) >= expires_at:
        raise error

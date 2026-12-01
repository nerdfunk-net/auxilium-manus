"""The signed confirmation token for a proposed device command (doc/AI_TOOL_CHAIN.md §13.2).

``propose_device_command`` signs what it is about to show the user: who, which device, which
commands, until when. The confirm endpoint refuses anything that does not match, so the model (or a
tampered request) cannot change the command or the device between the card and the click, and one
user's token is useless to another. Replaying a token within its lifetime re-runs the same read-only
commands, which the rate limit bounds.

The token holds no credential. It holds the address the card showed, so the confirm step can
refuse a run when the inventory has moved the device since. The key is derived from the
application secret.
"""

from __future__ import annotations

from dataclasses import dataclass

from services.ai_assistant import signed_token

# What may be signed as the parser of a proposal (``none`` keeps the raw output only).
TOKEN_PARSERS = ("none", "textfsm", "genie")
TOKEN_TTL_SECONDS = signed_token.TOKEN_TTL_SECONDS
MAX_TOKEN_CHARS = 4096
_KEY_CONTEXT = b"manus-ai-device-command-token-v1"


class InvalidTokenError(ValueError):
    """The token is malformed, forged, for another user or expired; never says which."""


@dataclass(frozen=True)
class DeviceCommandGrant:
    user_id: int
    source_id: str
    device_id: str
    device_name: str
    host: str
    commands: tuple[str, ...]
    expires_at: float
    # Which parser the user was shown on the card (§43); the raw output is kept in every case.
    parser: str = "none"


def _sign(body: bytes) -> bytes:
    return signed_token.sign(_KEY_CONTEXT, body)


def issue_token(
    *,
    user_id: int,
    source_id: str,
    device_id: str,
    device_name: str,
    host: str,
    commands: list[str],
    parser: str = "none",
    now: float | None = None,
) -> tuple[str, float]:
    """The token and its expiry (Unix seconds).

    ``signed_token.TokenTooLargeError`` when the token would exceed ``MAX_TOKEN_CHARS``.
    """
    if parser not in TOKEN_PARSERS:
        raise ValueError(f"unknown parser: {parser!r}")
    expires_at = signed_token.expiry(now)
    payload = {
        "u": user_id,
        "s": source_id,
        "d": device_id,
        "n": device_name,
        "h": host,
        "c": list(commands),
        "p": parser,
        "x": expires_at,
    }
    return signed_token.issue(_KEY_CONTEXT, payload, max_chars=MAX_TOKEN_CHARS), expires_at


def verify_token(token: object, *, user_id: int, now: float | None = None) -> DeviceCommandGrant:
    """The grant, or ``InvalidTokenError``. The signature is checked before the payload is read."""
    payload = signed_token.verify(
        _KEY_CONTEXT, token, max_chars=MAX_TOKEN_CHARS, error=InvalidTokenError
    )
    try:
        grant = DeviceCommandGrant(
            user_id=int(payload["u"]),
            source_id=str(payload["s"]),
            device_id=str(payload["d"]),
            device_name=str(payload["n"]),
            host=str(payload["h"]),
            commands=tuple(str(c) for c in payload["c"]),
            expires_at=float(payload["x"]),
            parser=str(payload.get("p", "none")),
        )
        if grant.parser not in TOKEN_PARSERS:
            raise ValueError("unknown parser")
    except (ValueError, KeyError, TypeError) as exc:
        raise InvalidTokenError from exc
    signed_token.check_holder(
        token_user_id=grant.user_id,
        expires_at=grant.expires_at,
        user_id=user_id,
        now=now,
        error=InvalidTokenError,
    )
    return grant

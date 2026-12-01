"""The signed confirmation token for a proposed workflow run (doc/AI_TOOL_CHAIN.md §16, §13.2).

``propose_workflow_run`` signs what the user is shown: who, which released workflow, the resolved
inputs and the devices. The confirm endpoint starts exactly that and nothing else, so the model (or
a tampered request) cannot change the inputs or the device list between the card and the click, and
one user's token is useless to another. The token holds no secret: secret-typed inputs are never
accepted from the model. The key is derived from the application secret.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Any

from services.ai_assistant import signed_token
from services.ai_assistant.released_run_builder import ProposedDevice

TOKEN_TTL_SECONDS = signed_token.TOKEN_TTL_SECONDS
MAX_TOKEN_CHARS = 16384
_KEY_CONTEXT = b"manus-ai-workflow-run-token-v1"


class InvalidRunTokenError(ValueError):
    """Malformed, forged, for another user or expired; never says which."""


@dataclass(frozen=True)
class WorkflowRunGrant:
    user_id: int
    workflow_id: int
    run_inputs: dict[str, Any]
    devices: tuple[ProposedDevice, ...]
    # The release this proposal was made against; the start refuses any other (or a changed) one.
    stamp: str
    # Random id so a confirmation can be used once.
    token_id: str
    expires_at: float


def _text(value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise TypeError
    return value


def _device(raw: Any) -> ProposedDevice:
    if not isinstance(raw, dict):
        raise TypeError
    name, driver, platform = raw["n"], raw["r"], raw["p"]
    for value in (name, driver, platform):
        if value is not None and not isinstance(value, str):
            raise TypeError
    if not isinstance(raw["v"], bool):
        raise TypeError
    return ProposedDevice(
        ip=str(raw["i"]),
        name=name,
        in_inventory=raw["v"],
        network_driver=driver,
        platform=platform,
    )


def _sign(body: bytes) -> bytes:
    return signed_token.sign(_KEY_CONTEXT, body)


def issue_run_token(
    *,
    user_id: int,
    workflow_id: int,
    run_inputs: dict[str, Any],
    devices: list[ProposedDevice],
    stamp: str,
    now: float | None = None,
) -> tuple[str, float]:
    """The token and its expiry (Unix seconds).

    ``signed_token.TokenTooLargeError`` when the token would exceed ``MAX_TOKEN_CHARS``.
    """
    expires_at = signed_token.expiry(now)
    payload = {
        "u": user_id,
        "w": workflow_id,
        "i": run_inputs,
        "d": [
            {
                "i": d.ip,
                "n": d.name,
                "v": d.in_inventory,
                "r": d.network_driver,
                "p": d.platform,
            }
            for d in devices
        ],
        "s": stamp,
        "j": secrets.token_hex(16),
        "x": expires_at,
    }
    return signed_token.issue(_KEY_CONTEXT, payload, max_chars=MAX_TOKEN_CHARS), expires_at


def verify_run_token(token: object, *, user_id: int, now: float | None = None) -> WorkflowRunGrant:
    """The grant, or ``InvalidRunTokenError``; the signature is checked before the payload."""
    payload = signed_token.verify(
        _KEY_CONTEXT, token, max_chars=MAX_TOKEN_CHARS, error=InvalidRunTokenError
    )
    try:
        inputs = payload["i"]
        if not isinstance(inputs, dict):
            raise TypeError
        grant = WorkflowRunGrant(
            user_id=int(payload["u"]),
            workflow_id=int(payload["w"]),
            run_inputs=inputs,
            devices=tuple(_device(d) for d in payload["d"]),
            stamp=_text(payload["s"]),
            token_id=_text(payload["j"]),
            expires_at=float(payload["x"]),
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise InvalidRunTokenError from exc
    signed_token.check_holder(
        token_user_id=grant.user_id,
        expires_at=grant.expires_at,
        user_id=user_id,
        now=now,
        error=InvalidRunTokenError,
    )
    return grant

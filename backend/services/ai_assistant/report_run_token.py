"""The signed confirmation token for a proposed report (doc/AI_TOOL_CHAIN.md §53, §13.2).

``propose_report`` signs what the user is shown: who, and the whole report (name, sections with
their queries, template). The confirm endpoint generates exactly that and nothing else, so the
model (or a tampered request) cannot change a query between the card and the click, and one
user's token is useless to another. The token holds no secret and generating a report only reads
and stores a snapshot, so unlike a workflow start it is not single-use: a second click makes a
second snapshot, bounded by the endpoint's rate limit and the per-user snapshot cap. The key is
derived from the application secret (and differs from the workflow token's key).
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import ValidationError

from models.report_definitions import ReportDefinitionCreate
from services.ai_assistant import signed_token

TOKEN_TTL_SECONDS = signed_token.TOKEN_TTL_SECONDS
# Twenty sections with a query each fit; a larger report is refused when it is proposed
# (``propose_report``), not when the user clicks.
MAX_TOKEN_CHARS = 65536
_KEY_CONTEXT = b"manus-ai-report-run-token-v1"


class InvalidReportTokenError(ValueError):
    """Malformed, forged, for another user or expired; never says which."""


@dataclass(frozen=True)
class ReportGrant:
    user_id: int
    report: ReportDefinitionCreate
    expires_at: float


def _sign(body: bytes) -> bytes:
    return signed_token.sign(_KEY_CONTEXT, body)


def issue_report_token(
    *, user_id: int, report: ReportDefinitionCreate, now: float | None = None
) -> tuple[str, float]:
    """The token and its expiry (Unix seconds).

    ``signed_token.TokenTooLargeError`` when the token would exceed ``MAX_TOKEN_CHARS``.
    """
    expires_at = signed_token.expiry(now)
    payload = {"u": user_id, "r": report.model_dump(mode="json"), "x": expires_at}
    return signed_token.issue(_KEY_CONTEXT, payload, max_chars=MAX_TOKEN_CHARS), expires_at


def verify_report_token(token: object, *, user_id: int, now: float | None = None) -> ReportGrant:
    """The grant, or ``InvalidReportTokenError``; the signature is checked before the payload."""
    payload = signed_token.verify(
        _KEY_CONTEXT, token, max_chars=MAX_TOKEN_CHARS, error=InvalidReportTokenError
    )
    try:
        grant = ReportGrant(
            user_id=int(payload["u"]),
            report=ReportDefinitionCreate.model_validate(payload["r"]),
            expires_at=float(payload["x"]),
        )
    except (ValueError, KeyError, TypeError, ValidationError) as exc:
        raise InvalidReportTokenError from exc
    signed_token.check_holder(
        token_user_id=grant.user_id,
        expires_at=grant.expires_at,
        user_id=user_id,
        now=now,
        error=InvalidReportTokenError,
    )
    return grant

"""The shared signing scheme of the confirmation tokens (H11, AT3-03, AT9a-03).

The purpose modules (``test_ai_device_token.py``, ``test_ai_workflow_run_token.py``,
``test_ai_report_run_token.py``) and the cross-purpose matrix (``test_ai_exec_tokens.py``) cover the
scheme through each verifier; this file pins the size check at issue: no token is issued that its
own verifier would refuse for its length.
"""

from __future__ import annotations

import pytest

from core.config import settings
from services.ai_assistant import signed_token

CONTEXT = b"test-context"


class Refused(ValueError):
    pass


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "secret_key", "k" * 40)


def _length(payload: dict) -> int:
    return len(signed_token.issue(CONTEXT, payload, max_chars=10**6))


def test_a_token_of_exactly_the_limit_is_issued_and_verifies() -> None:
    payload = {"t": "x" * 300}
    limit = _length(payload)

    token = signed_token.issue(CONTEXT, payload, max_chars=limit)

    assert len(token) == limit
    assert signed_token.verify(CONTEXT, token, max_chars=limit, error=Refused) == payload


def test_a_token_over_the_limit_is_not_issued() -> None:
    payload = {"t": "x" * 300}
    limit = _length(payload) - 1

    with pytest.raises(signed_token.TokenTooLargeError):
        signed_token.issue(CONTEXT, payload, max_chars=limit)

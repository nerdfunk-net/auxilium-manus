from __future__ import annotations

import base64
import json
import time

import pytest

from services.ai_assistant import workflow_run_token as module
from services.ai_assistant.released_run_builder import ProposedDevice
from services.ai_assistant.workflow_run_token import (
    InvalidRunTokenError,
    issue_run_token,
    verify_run_token,
)

D1 = ProposedDevice(ip="10.0.0.1", name="sw1", network_driver="cisco_xe", platform="ios")
D2 = ProposedDevice(ip="10.0.0.2", in_inventory=False)


def _issue(**kw):
    args = {
        "user_id": 7,
        "workflow_id": 3,
        "run_inputs": {"a": 1},
        "devices": [D1, D2],
        "stamp": "stamp-a",
    }
    return issue_run_token(**{**args, **kw})


def test_round_trip() -> None:
    token, expires = _issue()
    grant = verify_run_token(token, user_id=7)
    assert (grant.workflow_id, grant.run_inputs, grant.devices) == (3, {"a": 1}, (D1, D2))
    assert grant.expires_at == expires


def test_the_stamp_and_a_fresh_one_time_id_ride_along() -> None:
    first, _ = _issue()
    second, _ = _issue()
    a, b = verify_run_token(first, user_id=7), verify_run_token(second, user_id=7)
    assert a.stamp == "stamp-a"
    assert a.token_id != b.token_id and len(a.token_id) == 32


def test_other_user_is_refused() -> None:
    token, _ = _issue()
    with pytest.raises(InvalidRunTokenError):
        verify_run_token(token, user_id=8)


def test_expired_is_refused() -> None:
    token, _ = _issue(now=time.time() - 10_000)
    with pytest.raises(InvalidRunTokenError):
        verify_run_token(token, user_id=7)


def test_tampered_payload_is_refused() -> None:
    token, _ = _issue()
    other, _ = _issue(devices=[ProposedDevice(ip="6.6.6.6", in_inventory=False)])
    forged = other.split(".")[0] + "." + token.split(".")[1]
    with pytest.raises(InvalidRunTokenError):
        verify_run_token(forged, user_id=7)


@pytest.mark.parametrize("bad", [None, 5, "", "nodot", "a.b.c", "x" * 20000, "!!.??"])
def test_garbage_is_refused(bad: object) -> None:
    with pytest.raises(InvalidRunTokenError):
        verify_run_token(bad, user_id=7)


# -- correctly signed, malformed payload (AT13-06) -----------------------------------------------


def _signed(payload: object) -> str:
    """A token whose signature is right over ``payload``: only the payload checks can refuse it."""
    body = base64.urlsafe_b64encode(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).decode()
    return f"{body}.{base64.urlsafe_b64encode(module._sign(body.encode())).decode()}"


def _payload() -> dict:
    token, _ = _issue()
    return json.loads(base64.urlsafe_b64decode(token.split(".")[0]))


def _device_entry(**changes: object) -> dict:
    return {"i": "10.0.0.9", "n": "sw9", "v": True, "r": None, "p": None, **changes}


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"i": ["not", "a", "dict"]}, id="inputs-not-a-dict"),
        pytest.param({"d": ["not a dict"]}, id="device-not-a-dict"),
        pytest.param({"d": [_device_entry(n=5)]}, id="device-name-not-text"),
        pytest.param({"d": [_device_entry(r=["x"])]}, id="device-driver-not-text"),
        pytest.param({"d": [_device_entry(v="yes")]}, id="device-in-inventory-not-a-bool"),
        pytest.param({"d": [{"i": "10.0.0.9"}]}, id="device-entry-incomplete"),
        pytest.param({"s": ""}, id="empty-stamp"),
        pytest.param({"j": 7}, id="token-id-not-text"),
        pytest.param({"w": "five"}, id="workflow-id-not-a-number"),
        pytest.param({"x": "soon"}, id="expiry-not-a-number"),
        pytest.param({"u": None}, id="no-user"),
    ],
)
def test_a_signed_but_malformed_payload_is_refused(change: dict) -> None:
    assert verify_run_token(_signed(_payload()), user_id=7)  # the unchanged payload passes

    with pytest.raises(InvalidRunTokenError):
        verify_run_token(_signed({**_payload(), **change}), user_id=7)


def test_a_signed_body_that_is_not_json_or_base64_is_refused() -> None:
    for body in ("bm90IGpzb24=", "*not*base64*"):
        token = f"{body}.{base64.urlsafe_b64encode(module._sign(body.encode())).decode()}"
        with pytest.raises(InvalidRunTokenError):
            verify_run_token(token, user_id=7)


def test_a_signature_that_is_not_base64_is_refused() -> None:
    token, _ = _issue()
    with pytest.raises(InvalidRunTokenError):
        verify_run_token(token.split(".")[0] + ".éé", user_id=7)

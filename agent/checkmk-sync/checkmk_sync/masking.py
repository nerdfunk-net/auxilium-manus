"""Hiding secret values in logs, diffs and debug output.

``environment: development`` (config.yaml) turns the masking off for troubleshooting; the default
is to hide every value whose key looks like a secret.
"""

from __future__ import annotations

from typing import Any

MASK = "<hidden>"
_SECRET_PARTS = ("password", "passphrase", "secret", "community", "token", "key", "credential")
_REVEAL_SECRETS = False


def set_reveal_secrets(reveal: bool) -> None:
    """``True`` (environment: development) shows secret values in diffs, debug output and logs."""
    global _REVEAL_SECRETS
    _REVEAL_SECRETS = reveal


def reveal_secrets() -> bool:
    return _REVEAL_SECRETS


def secret_key(key: str) -> bool:
    if _REVEAL_SECRETS:
        return False
    lowered = key.lower()
    return any(part in lowered for part in _SECRET_PARTS)


def _mask_all(value: Any) -> Any:
    """Every leaf hidden (a list of secrets has no keys of its own to tell which item is one)."""
    if isinstance(value, dict):
        return {k: _mask_all(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask_all(v) for v in value]
    return MASK


def mask_leaves(value: Any) -> Any:
    """Structures keep their shape; the leaf values under secret-looking keys are hidden.

    A dict under a secret-looking key is walked (``snmp_community: {type: ..., community: ...}``
    keeps ``type``); a list under one is hidden leaf by leaf.
    """
    if isinstance(value, dict):
        return {
            k: _mask_all(v)
            if secret_key(str(k)) and isinstance(v, list)
            else MASK
            if secret_key(str(k)) and not isinstance(v, dict)
            else mask_leaves(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [mask_leaves(v) for v in value]
    return value


def mask_value(key: str, value: Any) -> Any:
    """One value under *key*: a structure is masked leaf by leaf, a plain value as a whole."""
    if isinstance(value, list) and secret_key(key):
        return _mask_all(value)
    if isinstance(value, (dict, list)):
        return mask_leaves(value)
    return MASK if secret_key(key) else value

"""Hiding secret values in logs, diffs and debug output.

``environment: development`` (config.yaml) turns the masking off for troubleshooting; the default
is to hide every value whose key looks like a secret.
"""

from __future__ import annotations

from typing import Any

MASK = "<hidden>"
_SECRET_PARTS = ("password", "secret", "community", "token", "key")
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


def mask_leaves(value: Any) -> Any:
    """Structures keep their shape; only the leaf values under secret-looking keys are hidden."""
    if isinstance(value, dict):
        return {
            k: MASK if secret_key(str(k)) and not isinstance(v, (dict, list)) else mask_leaves(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [mask_leaves(v) for v in value]
    return value


def mask_value(key: str, value: Any) -> Any:
    """One value under *key*: a structure is masked leaf by leaf, a plain value as a whole."""
    if isinstance(value, (dict, list)):
        return mask_leaves(value)
    return MASK if secret_key(key) else value

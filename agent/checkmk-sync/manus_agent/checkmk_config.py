"""``config.yaml`` of this agent: the Nautobot and CheckMK connections and the sync switch.

Secrets come from environment variables named in the file (``token_env``, ``password_env``);
neither value appears in an error message or a ``repr``. The mapping files (checkmk.yaml,
snmp_mapping.yaml, priority rules) are *not* here: they live in ``mapping_dir`` and are re-read
on every request, so editing them needs no restart.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from manus_agent.hostpolicy import host_blocked

DEFAULT_PATH = "config.yaml"
CONFIG_ENV = "MANUS_AGENT_CONFIG"
MAX_CONFIG_BYTES = 256 * 1024
ENVIRONMENTS = ("production", "development")
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


class ConfigFileError(ValueError):
    """config.yaml is unusable; the message never contains a secret."""


@dataclass(frozen=True)
class NautobotSettings:
    url: str
    token: str = field(repr=False)
    verify_ssl: bool = True
    timeout_seconds: float = 15.0


@dataclass(frozen=True)
class CheckmkSettings:
    url: str
    site: str
    username: str
    password: str = field(repr=False)
    verify_ssl: bool = True
    timeout_seconds: int = 30


@dataclass(frozen=True)
class AgentConfig:
    nautobot: NautobotSettings
    checkmk: CheckmkSettings
    mapping_dir: Path
    sync_enabled: bool
    # "development" shows secret values in diffs, debug output and logs; "production" hides them.
    environment: str = "production"


def _section(raw: Mapping[str, Any], key: str, allowed: set[str], *, required: bool) -> dict:
    value = raw.get(key)
    if value is None:
        if required:
            raise ConfigFileError(f"{key}: section is required")
        return {}
    if not isinstance(value, Mapping):
        raise ConfigFileError(f"{key}: must be a mapping")
    unknown = sorted(str(k) for k in set(value) - allowed)
    if unknown:
        raise ConfigFileError(f"{key}: unknown key {unknown[0]!r}")
    return dict(value)


def _text(section: Mapping[str, Any], label: str, name: str) -> str:
    value = section.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ConfigFileError(f"{label}.{name}: a non-empty text is required")
    return value.strip()


def _flag(section: Mapping[str, Any], label: str, name: str, default: bool) -> bool:
    value = section.get(name, default)
    if not isinstance(value, bool):
        raise ConfigFileError(f"{label}.{name}: must be true or false")
    return value


def _number(
    section: Mapping[str, Any], label: str, name: str, default: float, low: float, high: float
) -> float:
    value = section.get(name, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigFileError(f"{label}.{name}: must be a number")
    if not low <= value <= high:
        raise ConfigFileError(f"{label}.{name}: must be between {low:g} and {high:g}")
    return value


def _url(section: Mapping[str, Any], label: str) -> str:
    value = _text(section, label, "url")
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ConfigFileError(f"{label}.url: must be an http:// or https:// URL")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ConfigFileError(f"{label}.url: no credentials, query or fragment in the URL")
    if parts.path.startswith("//") or not parts.netloc or "://" in parts.path:
        raise ConfigFileError(f"{label}.url: the URL is malformed (a second scheme or '//' path)")
    if host_blocked(parts.hostname, loopback_blocked=False):
        raise ConfigFileError(
            f"{label}.url: this host is not allowed (link-local, multicast, unspecified or a "
            "cloud metadata name)"
        )
    return value.rstrip("/")


def _secret(
    section: Mapping[str, Any], label: str, env_key: str, inline_key: str, env: Mapping[str, str]
) -> str:
    """The environment variable wins over a value written into the file."""
    env_name = section.get(env_key)
    if env_name is not None:
        if not isinstance(env_name, str) or not _ENV_NAME.fullmatch(env_name):
            raise ConfigFileError(f"{label}.{env_key}: not a valid environment variable name")
        from_env = env.get(env_name, "").strip()
        if from_env:
            return from_env
    inline = section.get(inline_key)
    if isinstance(inline, str) and inline.strip():
        return inline.strip()
    where = f"environment variable {env_name} is not set" if env_name else "no secret given"
    raise ConfigFileError(f"{label}: {where} (set {label}.{env_key} or {label}.{inline_key})")


def parse_config(raw: Any, env: Mapping[str, str]) -> AgentConfig:
    if not isinstance(raw, Mapping):
        raise ConfigFileError("the file must contain a mapping")
    unknown = sorted(
        str(k) for k in set(raw) - {"nautobot", "checkmk", "mapping_dir", "sync", "environment"}
    )
    if unknown:
        raise ConfigFileError(f"unknown section {unknown[0]!r}")
    nb = _section(
        raw,
        "nautobot",
        {"url", "token", "token_env", "verify_ssl", "timeout_seconds"},
        required=True,
    )
    cmk = _section(
        raw,
        "checkmk",
        {"url", "site", "username", "password", "password_env", "verify_ssl", "timeout_seconds"},
        required=True,
    )
    sync = _section(raw, "sync", {"enabled"}, required=False)
    mapping_dir = raw.get("mapping_dir", "/app/config")
    if not isinstance(mapping_dir, str) or not mapping_dir.strip():
        raise ConfigFileError("mapping_dir: a non-empty path is required")
    environment = raw.get("environment", "production")
    if not isinstance(environment, str) or environment.strip().lower() not in ENVIRONMENTS:
        raise ConfigFileError("environment: must be 'production' or 'development'")
    return AgentConfig(
        nautobot=NautobotSettings(
            url=_url(nb, "nautobot"),
            token=_secret(nb, "nautobot", "token_env", "token", env),
            verify_ssl=_flag(nb, "nautobot", "verify_ssl", True),
            timeout_seconds=float(_number(nb, "nautobot", "timeout_seconds", 15, 1, 120)),
        ),
        checkmk=CheckmkSettings(
            url=_url(cmk, "checkmk"),
            site=_text(cmk, "checkmk", "site"),
            username=_text(cmk, "checkmk", "username"),
            password=_secret(cmk, "checkmk", "password_env", "password", env),
            verify_ssl=_flag(cmk, "checkmk", "verify_ssl", True),
            timeout_seconds=int(_number(cmk, "checkmk", "timeout_seconds", 30, 1, 300)),
        ),
        mapping_dir=Path(mapping_dir.strip()),
        sync_enabled=_flag(sync, "sync", "enabled", False),
        environment=environment.strip().lower(),
    )


def load_config(env: Mapping[str, str] | None = None) -> AgentConfig:
    """Read the file named by ``MANUS_AGENT_CONFIG`` (default ``config.yaml``)."""
    environment = os.environ if env is None else env
    path = Path(environment.get(CONFIG_ENV, "").strip() or DEFAULT_PATH)
    try:
        if path.stat().st_size > MAX_CONFIG_BYTES:
            raise ConfigFileError(f"{path}: larger than {MAX_CONFIG_BYTES} bytes")
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigFileError(f"{path}: cannot be read ({exc.strerror or 'error'})") from exc
    except yaml.YAMLError as exc:
        raise ConfigFileError(f"{path}: is not valid YAML") from exc
    try:
        return parse_config(raw, environment)
    except ConfigFileError as exc:
        raise ConfigFileError(f"{path}: {exc}") from exc

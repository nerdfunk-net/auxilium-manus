"""Per-request TTP shim connection settings and bearer token."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class TtpCredentials:
    base_url: str
    token: str = field(repr=False)
    timeout: float = 90.0
    verify_ssl: bool = True

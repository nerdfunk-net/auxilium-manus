"""TTP shim source configuration: a settings entry paired with a vault credential.

URL, verify_ssl and timeout live in ``settings`` under ``sources.ttp.<id>``; the bearer token is
a global ``token`` credential. Like pyATS, the shim runs on an internal Docker network over plain
http, so only the SSRF/URL checks apply. The rest is ``services.settings.source_config_base``.
"""

from __future__ import annotations

from core.safe_urls import validate_outbound_http_url
from services.settings.source_config_base import (
    CredentialedHttpSourceService,
    SourceConflictError,
    SourceNotFoundError,
)
from services.ttp.credentials import TtpCredentials
from services.ttp.errors import TtpValidationError


class TtpSourceNotFoundError(SourceNotFoundError):
    display_name = "TTP"


class TtpSourceConflictError(SourceConflictError):
    display_name = "TTP"


class TtpSourceConfigService(CredentialedHttpSourceService[TtpCredentials]):
    source_type = "ttp"
    display_name = "TTP"
    description_label = "TTP shim source"
    not_found_error = TtpSourceNotFoundError
    conflict_error = TtpSourceConflictError
    validation_error = TtpValidationError
    default_verify_ssl = False

    def _validate_url(self, url: str, *, verify_ssl: bool) -> str:
        return validate_outbound_http_url(url, resolve_dns=True)

    def _build_credentials(
        self, *, base_url: str, username: str | None, secret: str, timeout: float, verify_ssl: bool
    ) -> TtpCredentials:
        return TtpCredentials(
            base_url=base_url, token=secret, timeout=timeout, verify_ssl=verify_ssl
        )

"""Cisco Catalyst Center reads for Ask the Net, run as the calling user.

``DbCatalystCenterReader`` checks ``sources.catalyst_center:read`` on every call and returns the
usable Catalyst Center sources as ready-built device and details services (doc/AI_TOOL_CHAIN.md
§42). Credentials resolve here and never reach a tool: a tool only sees the services.

A source whose credentials do not load is skipped and logged with its error type only (the
message and traceback can carry credential text). No source at all is
``CatalystNotConfiguredError``; sources that all fail to load are
``CatalystSourcesUnusableError``: the user needs different advice for each.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Protocol

import service_factory
from core.database import SessionLocal
from services.ai_assistant.controller_reader import Controller, build_sources
from services.auth.rbac_service import RBACService
from services.catalyst_center.border_service import CatalystCenterBorderService
from services.catalyst_center.details_service import CatalystCenterDetailsService
from services.catalyst_center.device_service import CatalystCenterDeviceService
from services.catalyst_center.fabric_service import CatalystCenterFabricService
from services.catalyst_center.health_service import CatalystCenterHealthService
from services.catalyst_center.site_health_service import CatalystCenterSiteHealthService

logger = logging.getLogger(__name__)


class CatalystAccessError(Exception):
    """The user may not read Catalyst Center sources."""


class CatalystNotConfiguredError(Exception):
    """No Catalyst Center source is configured."""


class CatalystSourcesUnusableError(Exception):
    """Sources exist but none loads (credentials or settings fail): not the same as missing."""


@dataclass(frozen=True)
class CatalystSource:
    source_id: str
    devices: CatalystCenterDeviceService
    details: CatalystCenterDetailsService
    fabric: CatalystCenterFabricService | None = None
    health: CatalystCenterHealthService | None = None
    site_health: CatalystCenterSiteHealthService | None = None
    border: CatalystCenterBorderService | None = None


class CatalystReader(Protocol):
    """What the Catalyst Center tools read through (the surface puts one in the context)."""

    async def sources(self) -> tuple[CatalystSource, ...]: ...


_CONTROLLER = Controller(
    label="Catalyst Center",
    resource="sources.catalyst_center",
    access_error=CatalystAccessError,
    not_configured_error=CatalystNotConfiguredError,
    unusable_error=CatalystSourcesUnusableError,
)


def _make_source(source_id: str, credentials: Any) -> CatalystSource:
    return CatalystSource(
        source_id=source_id,
        devices=service_factory.build_catalyst_center_device_service(credentials),
        details=service_factory.build_catalyst_center_details_service(credentials),
        fabric=service_factory.build_catalyst_center_fabric_service(credentials),
        health=service_factory.build_catalyst_center_health_service(credentials),
        border=service_factory.build_catalyst_center_border_service(credentials),
        site_health=service_factory.build_catalyst_center_site_health_service(credentials),
    )


class DbCatalystCenterReader:
    """Builds the sources of one user; ``sources()`` raises the two errors above."""

    def __init__(self, user_id: int) -> None:
        self._user_id = user_id

    def _build(self) -> tuple[CatalystSource, ...]:
        return build_sources(
            _CONTROLLER,
            self._user_id,
            session_factory=SessionLocal,
            rbac_factory=RBACService,
            config_factory=service_factory.build_catalyst_center_source_config_service,
            make_source=_make_source,
            logger=logger,
        )

    async def sources(self) -> tuple[CatalystSource, ...]:
        return await asyncio.to_thread(self._build)

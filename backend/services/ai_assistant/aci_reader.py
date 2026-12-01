"""Cisco ACI reads for Ask the Net, run as the calling user.

``DbAciReader`` checks ``sources.aci:read`` on every call and returns the usable APIC sources as
ready-built services (doc/plans/ACI_TOOL_CHAIN.md). Credentials resolve here and never reach a
tool. A source whose credentials do not load is skipped and logged with its error type only.
No source at all is ``AciNotConfiguredError``; sources that all fail to load are
``AciSourcesUnusableError``.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from typing import Any, Protocol

import service_factory
from core.config import settings
from core.database import SessionLocal
from services.aci.details_service import AciDetailsService
from services.aci.device_service import AciDeviceService
from services.aci.endpoint_service import AciEndpointService
from services.aci.policy_cache import PolicyCache
from services.aci.policy_service import AciPolicyService
from services.aci.subnet_service import AciSubnetService
from services.ai_assistant.controller_reader import (
    Budget,
    Controller,
    build_sources,
    pick_and_charge,
)
from services.auth.rbac_service import RBACService

logger = logging.getLogger(__name__)


class AciAccessError(Exception):
    """The user may not read ACI sources."""


class AciNotConfiguredError(Exception):
    """No ACI source is configured."""


class AciSourcesUnusableError(Exception):
    """Sources exist but none loads (credentials or settings fail)."""


@dataclass(frozen=True)
class AciSource:
    source_id: str
    devices: AciDeviceService
    details: AciDetailsService
    endpoints: AciEndpointService
    subnets: AciSubnetService
    policy: AciPolicyService
    # Identifies the fabric and its credentials; keys the policy snapshot cache.
    cache_key: str = ""


def _cache_key(source_id: str, credentials: Any) -> str:
    """Source id plus a digest of the URL and credentials, so a changed password is a new key."""
    digest = hashlib.sha256(
        f"{credentials.base_url}\0{credentials.login_name}\0{credentials.password}".encode()
    ).hexdigest()[:16]
    return f"{source_id}:{digest}"


# A call can cost the APIC many reads (a cold policy snapshot is about 17), so it has a budget of
# its own per user, on top of the chat budget. Charged after the permission, before any request,
# once per APIC the call reads (D4-f).
BUDGET = Budget(bucket="ai-aci-read", attempts=settings.ai_aci_read_per_minute, window_seconds=60)


# The policy snapshots, one cache for the process: a snapshot is the same for anybody who may read
# the source, and it is keyed by ``AciSource.cache_key`` (a changed password is a new key). It
# lives with the reader, not in a tool module (AT8-04): a tool keeps no state. The permission is
# still checked on every call, before the cache is read.
POLICY_CACHE = PolicyCache()


class AciReader(Protocol):
    """What the ACI tools read through (the surface puts one in the context)."""

    async def sources(self, *, only: str | None = None, cost: int = 1) -> tuple[AciSource, ...]:
        """The usable sources (or the one named ``only``), ``cost`` charged per source; raises
        ``BudgetExceededError`` when the user's budget does not fit."""
        ...

    async def charge(self, cost: int) -> bool:
        """A late charge (a leaf walk known only after the first read); ``False`` = refused."""
        ...


_CONTROLLER = Controller(
    label="ACI",
    resource="sources.aci",
    access_error=AciAccessError,
    not_configured_error=AciNotConfiguredError,
    unusable_error=AciSourcesUnusableError,
)


def _make_source(source_id: str, credentials: Any) -> AciSource:
    return AciSource(
        source_id=source_id,
        devices=service_factory.build_aci_device_service(credentials),
        details=service_factory.build_aci_details_service(credentials),
        endpoints=service_factory.build_aci_endpoint_service(credentials),
        subnets=service_factory.build_aci_subnet_service(credentials),
        policy=service_factory.build_aci_policy_service(credentials),
        cache_key=_cache_key(source_id, credentials),
    )


class DbAciReader:
    """Builds the sources of one user; ``sources()`` raises the errors above."""

    def __init__(self, user_id: int) -> None:
        self._user_id = user_id

    def _build(self) -> tuple[AciSource, ...]:
        return build_sources(
            _CONTROLLER,
            self._user_id,
            session_factory=SessionLocal,
            rbac_factory=RBACService,
            config_factory=service_factory.build_aci_source_config_service,
            make_source=_make_source,
            logger=logger,
        )

    async def sources(self, *, only: str | None = None, cost: int = 1) -> tuple[AciSource, ...]:
        built = await asyncio.to_thread(self._build)
        return await pick_and_charge(
            built, only=only, cost=cost, budget=BUDGET, user_id=self._user_id
        )

    async def charge(self, cost: int) -> bool:
        return await BUDGET.charge(self._user_id, cost)

"""The source-building loop both controller readers share (H5, AT8-03).

``DbCatalystCenterReader`` and ``DbAciReader`` read the same way: check the read permission on
every call, list the configured sources, resolve each one's credentials and build its services,
skip (and log by error type only) a source whose credentials do not load, and tell "nothing
configured" apart from "nothing usable". Each reader passes its own permission, services and
errors; the session, permission service and logger are passed in by the reader so its module
stays the one tests patch.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any, Protocol

import service_factory
from services.auth.login_rate_limiter import RateLimitExceededError


class _SourceConfig(Protocol):
    def list_sources(self) -> Sequence[Mapping[str, Any]]: ...

    def resolve_credentials(self, source_id: str) -> Any: ...


@dataclass(frozen=True)
class Controller:
    """What a reader passes to ``build_sources``: names, permission and its three errors."""

    #: The product name in log lines ("Catalyst Center", "ACI").
    label: str
    #: The RBAC resource whose ``read`` the user needs (``sources.aci``).
    resource: str
    access_error: type[Exception]
    not_configured_error: type[Exception]
    unusable_error: type[Exception]


def build_sources[S](
    controller: Controller,
    user_id: int,
    *,
    session_factory: Callable[[], AbstractContextManager[Any]],
    rbac_factory: Callable[[Any], Any],
    config_factory: Callable[[Any], _SourceConfig],
    make_source: Callable[[str, Any], S],
    logger: logging.Logger,
) -> tuple[S, ...]:
    """The usable sources of ``user_id``, or one of the controller's three errors.

    Credentials stay inside ``make_source``; a failing source is logged with its error type
    only, because the message and traceback can carry credential text.
    """
    with session_factory() as db:
        if not rbac_factory(db).has_permission(user_id, controller.resource, "read"):
            raise controller.access_error
        config = config_factory(db)
        rows = config.list_sources()
        usable: list[S] = []
        for row in rows:
            source_id = str(row["source_id"])
            try:
                credentials = config.resolve_credentials(source_id)
            except Exception as exc:  # an unusable source must not hide a usable one
                logger.warning(
                    "AI assistant: %s source %r unavailable (%s)",
                    controller.label,
                    source_id,
                    type(exc).__name__,
                )
                continue
            usable.append(make_source(source_id, credentials))
    if not usable:
        if rows:
            logger.warning(
                "AI assistant: none of the %d %s source(s) is usable", len(rows), controller.label
            )
            raise controller.unusable_error
        logger.info("AI assistant: no %s source is configured", controller.label)
        raise controller.not_configured_error
    return tuple(usable)


# -- per-user budget (AT8-01, AT8-02; D4-b, D4-f) ----------------------------------------------


class BudgetExceededError(Exception):
    """The user's controller budget does not fit this call; nothing was spent."""


class SourceWithId(Protocol):
    """A controller source as the tools see it: an id is all they need."""

    @property
    def source_id(self) -> str: ...


class ControllerReader(Protocol):
    """The reader a Catalyst Center or ACI tool asks for the sources a call reads."""

    async def sources(self, *, only: str | None = None, cost: int = 1) -> tuple[Any, ...]: ...


@dataclass(frozen=True)
class Budget:
    """A per-user budget of controller reads, on top of the chat budget."""

    bucket: str
    attempts: int
    window_seconds: int

    async def charge(self, user_id: int, cost: int) -> bool:
        """Spend ``cost`` slots; ``False``, with nothing spent, when they do not fit.

        The slots are reserved one by one and all refunded when one is refused, so a call that
        is too expensive for what is left does not eat the budget of cheaper calls.
        """
        limiter = service_factory.build_user_rate_limiter(
            self.bucket, self.attempts, self.window_seconds
        )
        key = f"{self.bucket}:{user_id}"
        members: list[str] = []
        try:
            for _ in range(cost):
                members.append(await asyncio.to_thread(limiter.reserve, key))
        except RateLimitExceededError:
            for member in members:
                await asyncio.to_thread(limiter.release, key, member)
            return False
        return True


async def pick_and_charge[S: SourceWithId](
    sources: tuple[S, ...], *, only: str | None, cost: int, budget: Budget, user_id: int
) -> tuple[S, ...]:
    """The sources a call reads (all, or the one named ``only``), charged ``cost`` per source.

    Runs after the permission check (the sources exist only then) and before any controller
    request. Each source read costs its own slots, so the budget tracks controller load (D4-f).
    An unknown ``only`` answers no source and costs nothing.
    """
    picked = sources if only is None else tuple(s for s in sources if s.source_id == only)
    if picked and not await budget.charge(user_id, cost * len(picked)):
        raise BudgetExceededError
    return picked

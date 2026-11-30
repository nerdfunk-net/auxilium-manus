"""The source-building loop both controller readers share (H5, AT8-03).

``DbCatalystCenterReader`` and ``DbAciReader`` read the same way: check the read permission on
every call, list the configured sources, resolve each one's credentials and build its services,
skip (and log by error type only) a source whose credentials do not load, and tell "nothing
configured" apart from "nothing usable". Each reader passes its own permission, services and
errors; the session, permission service and logger are passed in by the reader so its module
stays the one tests patch.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any, Protocol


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

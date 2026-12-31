"""Nautobot reads for Ask the Net: the shared ``nautobot_read`` queries, run as the calling user.

``DbNautobotQueryReader`` checks ``sources.nautobot:read`` on every call, picks the first usable
Nautobot source (the same convention as the pages: "a page binds to the first source") and
returns a ``QueryContext`` for the library's query functions. The transport is the app's
``NautobotService`` (SSRF policy, TLS settings and credential handling stay in one place);
``NautobotServiceClient`` only maps its failures to short fixed messages, because the model must
never read raw upstream text.

The name vocabularies (roles, statuses, locations, ...) are cached per Nautobot instance and
token for the process, not per chat request: the toolbox is rebuilt on every request, so a cache
owned by it would never be hit.
"""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from dataclasses import dataclass
from typing import Protocol

from nautobot_read.client import GraphQLClient
from nautobot_read.context import QueryContext
from nautobot_read.vocabularies import VocabularyCache

import service_factory
from core.config import settings
from core.database import SessionLocal
from dependencies import nautobot_credentials_from_source_id
from services.ai_assistant.controller_reader import Budget, BudgetExceededError
from services.auth.rbac_service import RBACService
from services.nautobot.client import NautobotService
from services.nautobot.credentials import NautobotCredentials
from services.nautobot.graphql_client import NautobotServiceClient
from services.settings.settings_service import SettingsService

logger = logging.getLogger(__name__)

# Instances kept in the vocabulary cache. A change of URL or token is a new key, so old entries
# only pile up when sources are edited; the oldest is dropped past this bound.
MAX_CACHED_INSTANCES = 8


# Every Nautobot read of the assistant (the Nautobot tools, the inventory surface, the device-name
# check, neighbours, file comparison) draws on this one per-user bucket, on top of the chat budget
# (AT5-02, D4-a). One slot per Nautobot request, after the permission and the source lookup and
# before the request: a tool call is one slot, except an inventory filter check, which reads one
# value list per field it names. Not shared with the REST routes, so browsing the pages cannot use
# it up.
BUDGET = Budget(
    bucket="ai-nautobot-read", attempts=settings.ai_nautobot_read_per_minute, window_seconds=60
)

# What the model is told when the budget is spent (same shape as the ACI and Catalyst Center one).
BUDGET_REFUSAL = (
    "Too many Nautobot reads in a short time (each tool call counts against the budget); "
    "ask the user to try again in a minute."
)


@dataclass(frozen=True)
class SourcedQueryContext(QueryContext):
    """A ``QueryContext`` that also says which Nautobot source it reads (for the audit line)."""

    source_id: str | None = None


class NautobotAccessError(Exception):
    """The user may not read Nautobot data, or no usable Nautobot source is configured."""


_vocabularies: OrderedDict[str, VocabularyCache] = OrderedDict()


def vocabularies_for(scope: str, client: GraphQLClient) -> VocabularyCache:
    """The process-wide vocabulary cache of one Nautobot instance and token (``cache_scope``).

    The cached entry keeps the first client built for that scope; its credentials are the same
    by construction, because the scope is a digest of the URL and the token.
    """
    cache = _vocabularies.get(scope)
    if cache is None:
        cache = VocabularyCache(client)
        _vocabularies[scope] = cache
        while len(_vocabularies) > MAX_CACHED_INSTANCES:
            _vocabularies.popitem(last=False)
    else:
        _vocabularies.move_to_end(scope)
    return cache


class NautobotQueryReader(Protocol):
    async def context(self) -> QueryContext:
        """The query context for this user (``DbNautobotQueryReader``).

        Raises ``NautobotAccessError`` without the permission or a usable source, and
        ``controller_reader.BudgetExceededError`` when the user's ``ai-nautobot-read`` budget is
        spent (D4-a); the tool turns it into the refusal sentence.
        """
        ...


class DbNautobotQueryReader:
    """Builds the query context for one user; ``context()`` raises ``NautobotAccessError``."""

    def __init__(
        self, user_id: int, *, only_source: str | None = None, budget: bool = True
    ) -> None:
        self._user_id = user_id
        # A page with its own rate limit names its source and spends no AI budget.
        self._only_source = only_source
        self._budget = budget
        # The source the last ``_credentials()`` call picked; read by ``context()``.
        self._source_id: str | None = None

    def _credentials(self) -> NautobotCredentials:
        with SessionLocal() as db:
            if not RBACService(db).has_permission(self._user_id, "sources.nautobot", "read"):
                raise NautobotAccessError
            sources = [
                source
                for source in SettingsService(db).list_nautobot_source_summaries().sources
                if self._only_source in (None, source.source_id)
            ]
            for source in sources:
                try:
                    credentials = nautobot_credentials_from_source_id(source.source_id, db)
                    self._source_id = source.source_id
                    return credentials
                except Exception as exc:  # an unusable source must not hide a usable one
                    # The type says "bad config" from "database down" or "decryption failed";
                    # the message may carry credential text, so it stays out of this line.
                    logger.warning(
                        "AI assistant: Nautobot source %r unavailable (%s)",
                        source.source_id,
                        type(exc).__name__,
                    )
                    logger.debug("AI assistant: Nautobot source error detail", exc_info=True)
        if sources:
            logger.warning(
                "AI assistant: none of the %d Nautobot source(s) is usable", len(sources)
            )
        else:
            logger.info("AI assistant: no Nautobot source is configured")
        raise NautobotAccessError

    async def context(self, *, isolated: bool = False) -> QueryContext:
        """The query context for this user; charges one slot of ``BUDGET`` unless ``isolated``.

        ``isolated`` is for a caller that runs in an event loop of its own (a report generated in
        a worker thread). The app's Nautobot service keeps connection pools that belong to the
        main event loop, and the process-wide vocabulary cache holds a client built on them, so an
        isolated context uses neither: a service that was never started (it opens a connection per
        request, in whatever loop runs it) and a fresh vocabulary cache.
        """
        credentials = await asyncio.to_thread(self._credentials)
        # An isolated context is a report the user asked for with a click (own bucket, ``ai-report-
        # generate``), not a tool call. Raises ``BudgetExceededError`` before any client is built.
        if not isolated and self._budget and not await BUDGET.charge(self._user_id, 1):
            raise BudgetExceededError
        if isolated:
            client = NautobotServiceClient(NautobotService(), credentials)
            return SourcedQueryContext(
                client=client, vocabularies=VocabularyCache(client), source_id=self._source_id
            )
        client = NautobotServiceClient(service_factory.get_nautobot_app_service(), credentials)
        return SourcedQueryContext(
            client=client,
            vocabularies=vocabularies_for(credentials.cache_scope, client),
            source_id=self._source_id,
        )

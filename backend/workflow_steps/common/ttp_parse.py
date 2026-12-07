"""The ``ttp`` parser of the command steps: template from git, parsing in the TTP shim.

The application never runs a TTP template itself (it is code, doc/TTP_INTEGRATION.md). A step
prepares once, before any device is contacted, so a wrong source or template fails at once. A
shim problem later is recorded on each command and never fails a command that ran.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Iterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from services.parsing.ttp_template_files import aread_ttp_template, valid_name
from services.ttp.client import TtpShimClient
from services.ttp.errors import TtpError, TtpValidationError
from services.ttp.source_config_service import TtpSourceConfigService, TtpSourceNotFoundError

logger = logging.getLogger(__name__)

# What one request to the shim may carry (its own limits are higher).
_MAX_OUTPUTS = 50
_MAX_CHARS = 8_000_000
_PARALLEL_REQUESTS = 4  # the shim's concurrency: more would only queue there

SHIM_FAILED = "The TTP shim could not parse this output"


@dataclass(frozen=True)
class TtpConfig:
    source_id: str
    template: str


def parse_ttp_config(config: Mapping[str, Any], *, step_id: str) -> TtpConfig:
    """The two keys ``parser: ttp`` needs."""
    source_id = str(config.get("ttp_source_id") or "").strip()
    template = str(config.get("ttp_template") or "").strip()
    if not source_id:
        raise ValueError(f"{step_id}: ttp_source_id is required when parser is 'ttp'")
    if not template:
        raise ValueError(f"{step_id}: ttp_template is required when parser is 'ttp'")
    if not valid_name(template):
        raise ValueError(f"{step_id}: ttp_template must be a plain '.ttp' or '.txt' file name")
    return TtpConfig(source_id=source_id, template=template)


class TtpRun:
    """One prepared step: the template text and an open shim client."""

    def __init__(self, client: TtpShimClient, template: str) -> None:
        self._client = client
        self._template = template
        self._slots = asyncio.Semaphore(_PARALLEL_REQUESTS)

    async def parse(self, outputs: Mapping[str, str]) -> dict[str, dict[str, Any]]:
        """``command -> {"parsed", "error"}`` for one device's outputs."""
        entries: dict[str, dict[str, Any]] = {}
        for batch in _batches(outputs):
            entries.update(await self._parse_batch(batch))
        return entries

    async def _parse_batch(self, batch: dict[str, str]) -> dict[str, dict[str, Any]]:
        try:
            async with self._slots:
                results = await self._client.parse(self._template, list(batch.values()))
        except TtpError as exc:
            logger.warning("TTP parse failed kind=%s", exc.failure.kind)
            return {command: {"parsed": None, "error": SHIM_FAILED} for command in batch}
        return dict(zip(batch, results, strict=True))


def _batches(outputs: Mapping[str, str]) -> Iterator[dict[str, str]]:
    batch: dict[str, str] = {}
    size = 0
    for command, output in outputs.items():
        if batch and (len(batch) >= _MAX_OUTPUTS or size + len(output) > _MAX_CHARS):
            yield batch
            batch, size = {}, 0
        batch[command] = output
        size += len(output)
    if batch:
        yield batch


@asynccontextmanager
async def ttp_run(db: Session, config: TtpConfig, *, step_id: str) -> AsyncIterator[TtpRun]:
    """Resolve the source and read the template; raises ``ValueError`` for a wrong setup."""
    try:
        credentials = TtpSourceConfigService(db).resolve_credentials(config.source_id)
    except TtpSourceNotFoundError as exc:
        raise ValueError(f"{step_id}: {exc}") from exc
    template = await aread_ttp_template(config.template)
    try:
        client = await TtpShimClient(credentials).__aenter__()
    except TtpValidationError as exc:
        raise ValueError(f"{step_id}: {exc}") from exc
    try:
        yield TtpRun(client, template)
    finally:
        await client.__aexit__(None, None, None)

"""Read a device's backed-up config and turn it into the Config Map tree (doc/CONFIG_MAP.md).

The file is found by the same reader the Ask the Net tools use, so the path comes from the
repository's template and never from the caller.
"""

from __future__ import annotations

import asyncio
from typing import Any

from models.config_map import (
    ConfigMapNode,
    ConfigMapRepositories,
    ConfigMapRepository,
    ConfigMapResponse,
)
from services.ai_assistant.config_backup import (
    MAX_CONFIG_CHARS,
    ConfigBackupError,
    ConfigBackupReader,
    ConfigKind,
    DbConfigBackupReader,
)
from services.ai_assistant.device_access import DbDeviceResolver
from services.config_map.tree import group_nodes, hostname_of, parse_tree, redact_config


class SourceDeviceResolver(DbDeviceResolver):
    """Looks a device up only in the Nautobot source the user picked it from."""

    def __init__(self, user_id: int, source_id: str) -> None:
        super().__init__(user_id)
        self._source_id = source_id

    def _load_sources(self) -> list[tuple[str, Any]]:
        return [entry for entry in super()._load_sources() if entry[0] == self._source_id]


def build_reader(user_id: int, source_id: str) -> ConfigBackupReader:
    # The router has its own rate limit; the assistant's budget is not spent here.
    return DbConfigBackupReader(
        user_id, SourceDeviceResolver(user_id, source_id), check_rate=lambda: None
    )


async def list_repositories(reader: ConfigBackupReader) -> ConfigMapRepositories:
    found = await reader.list_repositories()
    return ConfigMapRepositories(
        repositories=[ConfigMapRepository(name=r.name, kinds=list(r.kinds)) for r in found]
    )


async def read_config_map(
    reader: ConfigBackupReader, device_name: str, kind: ConfigKind, repository: str | None
) -> ConfigMapResponse:
    backup = await reader.read(device_name, kind, repository)
    if backup.truncated:
        raise ConfigBackupError("This config is too large to show completely")
    nodes = await asyncio.to_thread(_build, backup.text)
    return ConfigMapResponse(
        title=hostname_of(nodes) or device_name,
        repository=backup.repository,
        committed_at=backup.committed_at,
        groups=group_nodes(nodes),
    )


def _build(text: str) -> list[ConfigMapNode]:
    return parse_tree(redact_config(text, max_chars=MAX_CONFIG_CHARS))

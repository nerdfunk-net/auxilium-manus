"""Config Map service and router."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from routers import config_map as router
from services.ai_assistant import device_access
from services.ai_assistant.config_backup import (
    BackupRepository,
    ConfigBackup,
    ConfigBackupDeniedError,
    ConfigBackupError,
)
from services.config_map import service

_USER = MagicMock(id=1)


def _reader(**kwargs) -> AsyncMock:
    reader = AsyncMock()
    reader.read.return_value = ConfigBackup(
        text=kwargs.get("text", "hostname LAB\nenable secret 9 Zq9SecretVal\n"),
        repository="configs",
        committed_at="2026-12-30T10:00:00+00:00",
        truncated=kwargs.get("truncated", False),
        device_id="d1",
    )
    reader.list_repositories.return_value = [
        BackupRepository("configs", "main", ("running",), None)
    ]
    return reader


@pytest.mark.asyncio
async def test_map_is_redacted_and_titled() -> None:
    result = await service.read_config_map(_reader(), "lab.example", "running", None)

    assert result.title == "LAB"
    assert "Zq9SecretVal" not in result.model_dump_json()


@pytest.mark.asyncio
async def test_title_falls_back_to_the_device_name() -> None:
    reader = _reader(text="ntp server 1.1.1.1\n")

    result = await service.read_config_map(reader, "r1", "running", None)

    assert result.title == "r1"


@pytest.mark.asyncio
async def test_a_cut_config_is_refused() -> None:
    with pytest.raises(ConfigBackupError, match="too large"):
        await service.read_config_map(_reader(truncated=True), "r1", "running", None)


@pytest.mark.asyncio
async def test_repositories_are_listed() -> None:
    result = await service.list_repositories(_reader())

    assert [(r.name, r.kinds) for r in result.repositories] == [("configs", ["running"])]


def test_resolver_only_looks_in_the_chosen_source() -> None:
    with patch.object(
        device_access.DbDeviceResolver, "_load_sources", return_value=[("a", 1), ("b", 2)]
    ):
        assert device_access.SourceDeviceResolver(1, "b")._load_sources() == [("b", 2)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "code"),
    [(ConfigBackupDeniedError(), 403), (ConfigBackupError("No backup file"), 400)],
)
async def test_router_maps_refusals(error: ConfigBackupError, code: int) -> None:
    with patch.object(service, "read_config_map", AsyncMock(side_effect=error)):
        with pytest.raises(HTTPException) as caught:
            await router.get_config_map("s", "r1", "running", None, _USER)

    assert caught.value.status_code == code


@pytest.mark.asyncio
async def test_router_hides_unexpected_errors() -> None:
    with patch.object(service, "list_repositories", AsyncMock(side_effect=RuntimeError("/srv/x"))):
        with pytest.raises(HTTPException) as caught:
            await router.get_repositories("s", _USER)

    assert caught.value.status_code == 500
    assert "/srv/x" not in str(caught.value.detail)

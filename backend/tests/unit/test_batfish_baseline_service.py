"""Baseline snapshot of a Batfish network: repository and service against in-memory SQLite."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from core.models.batfish_baselines import BatfishBaseline
from services.batfish.baseline_service import BaselineMark, BatfishBaselineService
from services.batfish.source_config_service import BatfishSourceConfigService
from workflow_steps.batfish_init_snapshot.executor import _sweep_old_snapshots


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    BatfishBaseline.metadata.create_all(engine, tables=[BatfishBaseline.__table__])
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_no_baseline_by_default(db: Session) -> None:
    assert BatfishBaselineService(db).get("lab", "net") is None


def test_set_replaces_the_previous_baseline(db: Session) -> None:
    service = BatfishBaselineService(db)
    service.set("lab", "net", "run-1", user_id=None)
    service.set("lab", "net", "run-2", user_id=None)
    assert service.get("lab", "net") == BaselineMark("run-2")
    assert service.by_network("lab") == {"net": BaselineMark("run-2")}


def test_clear_only_removes_the_named_network(db: Session) -> None:
    service = BatfishBaselineService(db)
    service.set("lab", "net-a", "run-1", user_id=None)
    service.set("lab", "net-b", "run-2", user_id=None)
    service.clear("lab", "net-a")
    assert service.by_network("lab") == {"net-b": BaselineMark("run-2")}


def test_protected_names_cover_every_source_of_a_network(db: Session) -> None:
    # Two sources can point at one coordinator, so retention protects by network name.
    service = BatfishBaselineService(db)
    service.set("lab", "net", "run-1", user_id=None)
    service.set("lab-2", "net", "run-2", user_id=None)
    service.set("lab", "other", "run-3", user_id=None)
    assert service.protected_snapshots("net") == {"run-1", "run-2"}


@pytest.mark.parametrize(
    ("entries", "state"),
    [
        ([{"name": "run-1", "metadata": {"creationTimestamp": "t1"}}], "ok"),
        ([{"name": "run-1", "metadata": {"creationTimestamp": "t2"}}], "replaced"),
        ([{"name": "run-2", "metadata": {}}], "missing"),
    ],
)
def test_a_recreated_snapshot_of_the_same_name_is_not_the_baseline(entries, state) -> None:
    assert BaselineMark("run-1", "t1").state(entries) == state


def test_clearing_a_source_removes_all_its_baselines_only(db: Session) -> None:
    service = BatfishBaselineService(db)
    service.set("lab", "a", "run-1", user_id=None)
    service.set("lab", "b", "run-2", user_id=None)
    service.set("other", "a", "run-3", user_id=None)
    service.clear_source("lab")
    assert service.by_network("lab") == {}
    assert service.protected_snapshots("a") == {"run-3"}


def test_deleting_a_source_clears_its_baselines(db: Session) -> None:
    BatfishBaselineService(db).set("lab", "net", "run-1", user_id=None)
    config = BatfishSourceConfigService(db)
    with patch.object(config, "_settings") as settings:
        config.delete_source("lab")
    settings.delete.assert_called_once()
    assert BatfishBaselineService(db).get("lab", "net") is None


@pytest.mark.asyncio
async def test_retention_keeps_a_stored_baseline(db: Session) -> None:
    BatfishBaselineService(db).set("lab", "net", "run-1", user_id=None)
    batfish = MagicMock()
    batfish.list_snapshots_with_metadata = AsyncMock(
        return_value=[
            {"name": f"run-{i}", "metadata": {"creationTimestamp": f"t{i}"}} for i in (1, 2, 3)
        ]
    )
    batfish.delete_snapshot = AsyncMock()
    await _sweep_old_snapshots(batfish, MagicMock(), network="net", retain=1, db=db)
    assert [c.kwargs["snapshot_name"] for c in batfish.delete_snapshot.call_args_list] == ["run-2"]


@pytest.mark.asyncio
async def test_retention_deletes_nothing_when_baselines_cannot_be_read() -> None:
    engine = create_engine("sqlite://")  # no table
    batfish = MagicMock()
    batfish.list_snapshots_with_metadata = AsyncMock(
        return_value=[{"name": "run-1", "metadata": {}}, {"name": "run-2", "metadata": {}}]
    )
    batfish.delete_snapshot = AsyncMock()
    with Session(engine) as session:
        await _sweep_old_snapshots(batfish, MagicMock(), network="net", retain=1, db=session)
    batfish.delete_snapshot.assert_not_called()

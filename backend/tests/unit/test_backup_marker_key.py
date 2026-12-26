"""``git_repositories.backup_marker_key``: what may be saved, and how its rows are read."""

from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from core.models import Base, DeviceDataRecord
from models.git_repositories import GitRepositoryUpdateRequest
from repositories.device_data_records_repository import DeviceDataRecordRepository


@pytest.mark.parametrize(
    "key", ["backup_checked", "backup:checked", "seen_{nautobot.location.name}"]
)
def test_a_usable_key_is_kept(key: str) -> None:
    assert GitRepositoryUpdateRequest(backup_marker_key=f"  {key} ").backup_marker_key == key


def test_an_empty_key_clears_it() -> None:
    assert GitRepositoryUpdateRequest(backup_marker_key=" ").backup_marker_key == ""


@pytest.mark.parametrize(
    "key", ["a{b", "a}b", "{device}", "{secret.value}", "{nautobot.na me}", "a\nb", "a\x00"]
)
def test_an_unusable_key_is_refused(key: str) -> None:
    with pytest.raises(ValidationError):
        GitRepositoryUpdateRequest(backup_marker_key=key)


def test_only_the_times_of_the_asked_devices_are_read() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[DeviceDataRecord.__table__])
    with Session(engine) as db:
        for name, key in (("r1", "k"), ("r2", "k"), ("r3", "other")):
            db.add(DeviceDataRecord(device_name=name, storage_key=key, data={"big": 1}))
        db.commit()

        rows = DeviceDataRecordRepository(db).updated_at_by_key("k", ["r1", "r3"])

    assert [(name, type(at)) for name, at in rows] == [("r1", datetime)]

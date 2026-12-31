"""Saved topology maps against real PostgreSQL: racing writes are taken one at a time.

The service checks the name and the version before it writes; only PostgreSQL's advisory lock
keeps two writers from both passing those checks (SQLite, used by the unit tests, has none).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

import core.database as db_mod
from core.domain_exceptions import ConflictError
from models.topology_maps import MapContent, TopologyMapCreate, TopologyMapUpdate
from services.topology_map.saved_maps import SavedMapService

pytestmark = [
    pytest.mark.integration,
    pytest.mark.postgres,
    pytest.mark.usefixtures("require_postgres"),
]

_NAME = "it-topology-map-race"
_RACERS = 6


def _run[T](action: Callable[[SavedMapService], T]) -> T:
    session = db_mod.SessionLocal()
    try:
        return action(SavedMapService(session))
    finally:
        session.close()


def _new() -> TopologyMapCreate:
    return TopologyMapCreate(name=_NAME, content=MapContent(source_id="main"))


@pytest.fixture
def user_id(admin_user) -> Iterator[int]:
    yield admin_user.id
    for item in _run(lambda s: s.list(admin_user.id)).maps:
        if item.name.startswith(_NAME):
            _run(lambda s, map_id=item.id: s.delete(map_id, admin_user.id))


def _race(action: Callable[[SavedMapService, int], object]) -> list[str]:
    start = Barrier(_RACERS)

    def racer(index: int) -> str:
        start.wait(timeout=10)
        try:
            _run(lambda service: action(service, index))
        except ConflictError:
            return "conflict"
        return "saved"

    with ThreadPoolExecutor(max_workers=_RACERS) as pool:
        return list(pool.map(racer, range(_RACERS)))


def test_racing_creates_of_one_name_make_one_map(user_id: int) -> None:
    outcomes = _race(lambda service, _index: service.create(_new(), user_id))

    assert outcomes.count("saved") == 1
    assert [m.name for m in _run(lambda s: s.list(user_id)).maps].count(_NAME) == 1


def test_saves_racing_with_one_version_let_exactly_one_through(user_id: int) -> None:
    created = _run(lambda s: s.create(_new(), user_id))

    outcomes = _race(
        lambda service, index: service.update(
            created.id,
            TopologyMapUpdate(description=f"racer {index}", expected_updated_at=created.updated_at),
            user_id,
        )
    )

    assert outcomes.count("saved") == 1

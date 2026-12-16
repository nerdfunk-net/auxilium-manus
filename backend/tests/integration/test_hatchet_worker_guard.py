"""The test session refuses to run next to another active Hatchet worker.

A foreign worker would receive some of the test runs and look for them in its own database.
The engine is replaced by a stand-in here: starting a real second worker would run the
development worker's scheduled jobs against the development database.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from tests.integration.helpers import hatchet_worker as hw

pytestmark = pytest.mark.integration


def _worker(name: str, status: str) -> SimpleNamespace:
    return SimpleNamespace(name=name, status=SimpleNamespace(value=status))


@pytest.fixture
def engine_workers(monkeypatch):
    import hatchet.client as client

    def _set(*workers: SimpleNamespace) -> None:
        stand_in = SimpleNamespace(list=lambda: SimpleNamespace(rows=list(workers)))
        # ``workers`` is a read-only property of the client, so it is replaced on the class.
        monkeypatch.setattr(type(client.hatchet), "workers", property(lambda _self: stand_in))

    return _set


def test_an_active_development_worker_is_reported(engine_workers) -> None:
    engine_workers(
        _worker("auxilium-manus-live-worker", "ACTIVE"),
        _worker("auxilium-manus-background-worker", "ACTIVE"),
    )

    assert hw.foreign_active_workers() == [
        "auxilium-manus-background-worker",
        "auxilium-manus-live-worker",
    ]


def test_our_own_and_inactive_workers_are_not_foreign(engine_workers) -> None:
    engine_workers(
        _worker(hw.WORKER_NAME, "ACTIVE"),
        _worker("auxilium-manus-live-worker", "INACTIVE"),
        _worker("auxilium-manus-live-worker", "PAUSED"),
    )

    assert hw.foreign_active_workers() == []


def test_a_test_worker_left_by_a_killed_session_is_reported_before_the_start(
    engine_workers,
) -> None:
    engine_workers(_worker(hw.WORKER_NAME, "ACTIVE"))

    assert hw.foreign_active_workers(before_start=True) == [hw.WORKER_NAME]
    assert hw.foreign_active_workers() == []

"""Pure helpers of services.batfish.snapshot_diff."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from services.batfish.credentials import BatfishConnection
from services.batfish.snapshot_diff import (
    SnapshotDiff,
    compare_snapshots,
    previous_snapshot,
    row_nodes,
)


def _entry(name: str, stamp: str) -> dict:
    return {"name": name, "metadata": {"creationTimestamp": stamp}}


def test_previous_snapshot_is_chosen_by_time_not_by_name() -> None:
    entries = [_entry("run-10", "2026-01-02"), _entry("run-9", "2026-01-01"), _entry("z", "")]
    assert previous_snapshot(entries, "run-10") == "run-9"
    assert previous_snapshot(entries, "run-9") is None


@pytest.mark.parametrize(
    ("row", "nodes"),
    [
        ({"Node": "r1"}, ["r1"]),
        ({"Flow": {"ingressNode": "r3"}}, ["r3"]),
        ({"Flow": "not a dict"}, []),
        (
            {"Interface": {"hostname": "r1"}, "Snapshot_Remote_Interface": {"hostname": "r2"}},
            ["r1", "r2"],
        ),
        (
            {"Interface": {"hostname": "r1"}, "Reference_Remote_Interface": {"hostname": "r2"}},
            ["r1", "r2"],
        ),
        ({"Node": "r1", "Snapshot_Remote_Node": None, "Reference_Remote_Node": "r2"}, ["r1", "r2"]),
    ],
)
def test_row_nodes_names_both_ends_of_a_session(row, nodes) -> None:
    assert row_nodes(row) == nodes


def test_a_session_change_is_counted_for_both_peers() -> None:
    row = {"Interface": {"hostname": "r1"}, "Reference_Remote_Interface": {"hostname": "r2"}}
    diff = SnapshotDiff(rows={"ospf": {"q": [row]}}, missing_devices=[], added_devices=[])
    assert diff.changes_by_node() == {"r1": "ospf: 1", "r2": "ospf: 1"}
    assert diff.counts == {"ospf": 1}


async def _compare(presence: list[dict], rows: list[dict]) -> SnapshotDiff:
    async def differential(connection, *, question, **kwargs):
        return presence if question == "nodeProperties" else rows

    batfish = MagicMock()
    batfish.differential = AsyncMock(side_effect=differential)
    return await compare_snapshots(
        batfish,
        BatfishConnection(host="h", port=1),
        batfish_network="n",
        snapshot="new",
        reference_snapshot="old",
        checks=["routes"],
    )


@pytest.mark.asyncio
async def test_rows_of_one_sided_devices_are_left_out_and_empty_names_ignored() -> None:
    diff = await _compare(
        [{"Node": "r3", "KeyPresence": "Only in Reference"}, {"KeyPresence": "Only in Snapshot"}],
        [{"Node": "r3"}, {"Node": "r1"}],
    )
    assert diff.missing_devices == ["r3"]
    assert diff.added_devices == []
    assert diff.counts == {"routes": 1}

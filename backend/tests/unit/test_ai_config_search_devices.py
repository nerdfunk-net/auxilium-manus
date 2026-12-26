"""search_config_backups over selected devices: filters and ``match='absent'`` (§66.20).

The inventory is the starting point, so "without a match" is only said of a file that was read
completely; everything else is unknown.
"""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from _ai_helpers import InMemoryResultBackend, call_handler

from services.ai_assistant import config_backup as cb
from services.ai_assistant.config_device_scan import DbDeviceSearchReader
from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.results.access import RESULT_STORE_KEY
from services.ai_assistant.results.store import ResultStore
from services.ai_assistant.tools import config_backup_tools as tools
from services.ai_assistant.tools.base import ToolContext

REPO = {
    "name": "backups",
    "branch": "main",
    "config_path_running": "{nautobot.location.name}/{device.name}.cfg",
    "config_path_startup": None,
}


def _device(name: str, city: str = "Berlin", role: str = "Network", key: str = "") -> dict:
    return {
        "id": key or f"id-{name}",
        "name": name,
        "location": {"id": "l", "name": city},
        "location_path": f"Germany → {city}",
        "role": {"name": role},
        "platform": {"name": "ios", "network_driver": "cisco_ios"},
    }


class Scope:
    def __init__(self, devices: list[dict], holds: bool = True) -> None:
        self.rows, self.holds, self.listed = devices, holds, 0
        self.source_id = "nautobot"

    async def held_permissions(self, required: Any) -> frozenset[str]:
        return frozenset(required) if self.holds else frozenset()

    async def devices(self) -> list[dict]:
        self.listed += 1
        return self.rows

    async def inventory(self) -> Any:
        raise AssertionError("no term was asked")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for path, text in {
        "Berlin/r1.cfg": "hostname r1\nusername noc privilege 15\n",
        "Berlin/r2.cfg": "hostname r2\nusername admin\n",
        "Paris/r3.cfg": "hostname r3\nusername noc\n",
    }.items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return tmp_path


class Harness:
    def __init__(self, root: Path, devices: list[dict], *, holds=True, sharing=None) -> None:
        self.scope = Scope(devices, holds)
        self.checkouts = 0
        self.rate_checks = 0

        @asynccontextmanager
        async def checkout(_repo):
            self.checkouts += 1
            yield root

        def rate() -> None:
            self.rate_checks += 1

        reader = DbDeviceSearchReader(
            7,
            resolver=None,  # type: ignore[arg-type]
            checkout=checkout,
            load_repositories=lambda: [REPO],
            check_permission=lambda: None,
            check_search_rate=rate,
            scope=self.scope,
        )
        self.ctx = ToolContext(
            user_id=7,
            redactor=Redactor(),
            extras={
                tools.CONFIG_READER_KEY: reader,
                RESULT_STORE_KEY: ResultStore(InMemoryResultBackend()),
            },
            sharing=sharing or SharingPolicy(inventory=True, content=True),
        )

    def call(self, **arguments: Any):
        arguments.setdefault("query", "username noc")
        return call_handler(
            tools.build_config_backup_tools(), "search_config_backups", self.ctx, **arguments
        )

    def answer(self, **arguments: Any) -> dict[str, Any]:
        out = self.call(**arguments)
        assert not out.is_error, out.content
        return json.loads(out.content)


def _by_result(answer: dict[str, Any]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for row in answer["rows"]:
        found.setdefault(row["result"], []).append(row["device"])
    return found


ALL = [_device("r1"), _device("r2"), _device("r3", "Paris"), _device("r4")]
MANY = [*ALL, *(_device(f"x{n}") for n in range(30))]


def test_absent_names_only_devices_whose_file_was_read(root: Path) -> None:
    answer = Harness(root, ALL).answer(match="absent")

    assert _by_result(answer) == {"no_match": ["r2"], "unknown": ["r4"], "match": ["r1", "r3"]}
    assert answer["devices_selected"] == 4
    assert (answer["with_match"], answer["without_match"], answer["unknown"]) == (2, 1, 1)
    assert answer["unknown_reasons"] == {"no_backup": 1}


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"location": "berlin"}, {"match": ["r1"]}),
        ({"location": "Germany"}, {"match": ["r1", "r3"]}),
        ({"role": "firewall"}, {}),
        ({"location": "Paris", "role": "network"}, {"match": ["r3"]}),
    ],
)
def test_filters_select_the_devices(root: Path, filters: dict, expected: dict) -> None:
    found = _by_result(Harness(root, ALL).answer(**filters))

    assert {k: v for k, v in found.items() if k == "match"} == expected


def test_every_selected_device_is_in_exactly_one_group(root: Path, monkeypatch) -> None:
    (root / "Berlin/r2.cfg").write_bytes(b"\xff\xfe")
    devices = [*ALL, _device("", key="id-nameless"), _device("r1", key="id-twin")]

    answer = Harness(root, devices).answer(match="absent")

    total = answer["with_match"] + answer["without_match"] + answer["unknown"]
    assert total == answer["devices_selected"] == 6
    assert answer["unknown_reasons"] == {
        "no_backup": 1,
        "not_readable": 1,
        "path_unbuildable": 1,
        "shared_backup_file": 2,
    }


def test_a_file_shared_with_a_device_outside_the_filter_is_unknown(root: Path) -> None:
    twin = _device("r1", role="Server", key="id-twin")

    answer = Harness(root, [_device("r1"), twin]).answer(role="Network", match="absent")

    assert answer["unknown_reasons"] == {"shared_backup_file": 1}


def test_out_of_time_is_unknown_not_absent(root: Path, monkeypatch) -> None:
    monkeypatch.setattr(cb, "SEARCH_DEADLINE_SECONDS", -1.0)

    answer = Harness(root, ALL[:2]).answer(match="absent")

    assert answer["without_match"] == 0
    assert answer["unknown_reasons"] == {"time_limit": 2}


def test_present_rows_carry_redacted_lines(root: Path) -> None:
    (root / "Berlin/r1.cfg").write_text("username noc password 0 S3cretPassw0rd\n")

    out = Harness(root, ALL[:1]).call(location="Berlin")

    assert "username noc" in out.content and "S3cretPassw0rd" not in out.content


@pytest.mark.parametrize("arguments", [{"match": "absent"}, {"location": "Berlin"}])
@pytest.mark.parametrize(
    ("holds", "sharing", "needs"),
    [
        (False, None, "sources.nautobot:read"),
        (True, SharingPolicy(inventory=False, content=True), "inventory"),
        (True, SharingPolicy(inventory=True, content=False), "content_data"),
    ],
)
def test_a_missing_right_reads_nothing(root, arguments, holds, sharing, needs) -> None:
    harness = Harness(root, ALL, holds=holds, sharing=sharing)

    out = harness.call(**arguments)

    assert needs in out.content
    assert (harness.scope.listed, harness.checkouts, harness.rate_checks) == (0, 0, 0)


def test_the_stored_table_needs_both_permissions_and_switches(root: Path) -> None:
    harness = Harness(root, MANY)
    answer = harness.answer(match="absent")

    stored = asyncio.run(harness.ctx.extras[RESULT_STORE_KEY].get(7, answer["handle"]))

    assert stored.permissions == {"git.files:read", "sources.nautobot:read"}
    assert {c.value for c in stored.data_classes} == {"content_data", "inventory_data"}


def test_a_glossary_word_selects_the_devices(root: Path, monkeypatch) -> None:
    from services.ai_assistant.tools import config_device_search

    async def selected(_ctx: object, _reader: object, term: str) -> dict[str, str]:
        assert term == "not-lab"
        return {"id-r3": "r3"}

    async def inventory() -> object:
        return object()

    monkeypatch.setattr(config_device_search, "term_device_ids", selected)
    harness = Harness(root, ALL)
    harness.scope.inventory = inventory  # type: ignore[method-assign]

    answer = harness.answer(term="not-lab")

    assert _by_result(answer) == {"match": ["r3"]}
    assert answer["devices_selected"] == 1


def test_without_filters_the_inventory_is_not_read(root: Path) -> None:
    harness = Harness(root, ALL, holds=False, sharing=SharingPolicy(content=True))

    answer = harness.answer()

    assert [m["device"] for m in answer["matches"]] == ["r1", "r3"]
    assert harness.scope.listed == 0


def test_without_the_file_permission_nothing_is_read(root: Path) -> None:
    def denied() -> None:
        raise cb.ConfigBackupDeniedError

    scope = Scope(ALL)
    reader = DbDeviceSearchReader(
        7,
        resolver=None,
        scope=scope,
        check_permission=denied,
        check_search_rate=lambda: pytest.fail("charged"),
    )

    async def keep():
        return lambda _row: True

    with pytest.raises(cb.ConfigBackupDeniedError):
        asyncio.run(reader.search_devices("x", "text", "running", False, None, 5, str, keep=keep))
    assert scope.listed == 0


# -- review 2026-12-26: one file, two names; lines that are missing ----------------------------


def test_two_names_of_one_file_are_not_two_backups(root: Path) -> None:
    os.link(root / "Berlin/r1.cfg", root / "Berlin/alias.cfg")

    answer = Harness(root, [_device("r1"), _device("alias")]).answer(match="absent")

    assert answer["unknown_reasons"] == {"shared_backup_file": 2}
    assert (answer["with_match"], answer["without_match"]) == (0, 0)


def test_names_that_differ_in_case_never_share_a_backup(root: Path) -> None:
    """On a case-insensitive checkout both paths open one file, on others R1 has none."""
    answer = Harness(root, [_device("r1"), _device("R1", key="id-upper")]).answer(match="absent")

    assert answer["with_match"] <= 1 and answer["without_match"] == 0
    assert answer["unknown"] == 2 - answer["with_match"]


def test_a_twin_outside_the_filter_counts_by_file_not_by_name(root: Path) -> None:
    os.link(root / "Berlin/r1.cfg", root / "Berlin/alias.cfg")
    devices = [_device("r1"), _device("alias", role="Server")]

    answer = Harness(root, devices).answer(role="Network")

    assert answer["unknown_reasons"] == {"shared_backup_file": 1}


def test_lines_cut_by_limit_are_said(root: Path) -> None:
    answer = Harness(root, ALL).answer(location="Germany", limit=1)

    rows = {r["device"]: r for r in answer["rows"]}
    assert rows["r1"]["lines"] and rows["r1"]["lines_missing"] is None
    assert (rows["r3"]["lines"], rows["r3"]["lines_missing"]) == (None, "limit")
    assert answer["matches_without_lines"] == {"limit": 1}
    assert "limit" in answer["note"]


def test_lines_cut_by_the_deadline_are_said(root: Path, monkeypatch) -> None:
    async def out_of_time(*_args: object) -> tuple[tuple[()], bool]:
        return (), True

    monkeypatch.setattr(DbDeviceSearchReader, "_redacted_hits", staticmethod(out_of_time))

    answer = Harness(root, ALL[:1]).answer(location="Germany")

    assert answer["matches_without_lines"] == {"time_limit": 1}
    assert answer["partial"] is True and "not shown" in answer["note"]


def test_lines_withheld_by_redaction_are_said(root: Path, monkeypatch) -> None:
    def over_budget(_text: str) -> str:
        raise ValueError("budget")

    monkeypatch.setattr(tools, "_file_redactor", lambda _ctx: over_budget)

    out = Harness(root, ALL[:1]).call(location="Germany")

    assert "not_quotable" in out.content and "username noc privilege" not in out.content

"""Report tools: the catalog is always visible, values only with the report-data opt-in."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from models.ai_assistant import ReportsContext
from models.reports import DatasetInfo, FieldInfo, QueryResult, ReportQuery, ResultColumn
from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.providers.base import ToolCall
from services.ai_assistant.report_reader import (
    ReportAccessError,
    ReportListing,
    ReportNotFoundError,
)
from services.ai_assistant.surfaces import build_reports_session
from services.ai_assistant.tools import report_tools as tools
from services.reports.errors import ReportQueryError

CATALOG = [
    DatasetInfo(
        name="inventory",
        mode="device",
        fields=[
            FieldInfo(
                name="location", type="string", null_share=0.0, sample_values=["SECRET-SITE"]
            ),
            FieldInfo(name="ports", type="number", null_share=0.1, sample_values=["48"]),
        ],
        last_collected_at=None,
    )
]

RESULT = QueryResult(
    columns=[
        ResultColumn(key="location", label="location", type="string"),
        ResultColumn(key="snmp_password", label="snmp_password", type="string"),
        ResultColumn(key="devices", label="devices", type="number"),
    ],
    rows=[[f"dc{i}", "hunter2hunter2", i] for i in range(120)],
    truncated=False,
)

SNAPSHOT = {
    "id": 7,
    "name": "Fleet - now",
    "content": {
        "name": "Fleet",
        "description": None,
        "sections": [
            {
                "section": {
                    "id": "s1",
                    "title": "Per site",
                    "text": "Look at dc1",
                    "presentation": "table",
                },
                "status": "ok",
                "result": RESULT.model_dump(mode="json"),
                "error": None,
                "truncated": False,
            },
            {
                "section": {"id": "s2", "title": "Broken", "text": None, "presentation": "table"},
                "status": "error",
                "result": None,
                "error": "unknown dataset 'x'",
                "truncated": False,
            },
        ],
    },
}


class FakeReportReader:
    def __init__(self, denied: bool = False) -> None:
        self.denied = denied
        self.ran: list[ReportQuery] = []

    def _check(self) -> None:
        if self.denied:
            raise ReportAccessError

    async def catalog(self, source_id):
        self._check()
        return CATALOG

    async def run_query(self, query):
        self._check()
        self.ran.append(query)
        return RESULT

    async def validate_query(self, query):
        self._check()
        if query.dataset != "inventory":
            raise ReportQueryError(f"unknown dataset {query.dataset!r}")

    async def list_reports(self, limit):
        self._check()
        reports = [
            {
                "id": 1,
                "name": "Fleet",
                "sections": [{"id": "s1", "title": "Per site", "dataset": "inventory"}],
                "snapshots": [
                    {"id": 7, "status": "complete", "generated_at": "2026-10-12T10:00:00Z"}
                ],
            }
        ]
        return ReportListing(total=len(reports), reports=reports[:limit])

    async def get_report(self, report_id):
        self._check()
        if report_id != 1:
            raise ReportNotFoundError
        return {"id": 1, "name": "Fleet", "sections": [{"id": "s1", "title": "Per site"}]}

    async def get_snapshot(self, snapshot_id):
        self._check()
        if snapshot_id != 7:
            raise ReportNotFoundError
        return SNAPSHOT


def _session(*, report_data=False, denied=False):
    reader = FakeReportReader(denied)
    session = build_reports_session(
        user_id=1,
        context=ReportsContext(surface="reports", source_id="report_data"),
        reader=reader,
        sharing=SharingPolicy(report_data=report_data),
    )
    return session, reader


def _call(session, tool: str, **input_: Any):
    return asyncio.run(session.toolbox.execute(ToolCall("1", tool, input_)))


QUERY = {"dataset": "inventory", "group_by": ["location"], "metrics": [{"op": "count"}]}


def test_surface_offers_the_report_tools() -> None:
    session, _ = _session()

    assert {s.name for s in session.toolbox.specs()} == {
        "list_datasets",
        "describe_dataset",
        "preview_report_query",
        "list_reports",
        "get_report_results",
        "propose_query",
        "propose_report_outline",
        "propose_section_text",
    }


def test_catalog_tools_work_without_opt_in_and_never_send_sample_values() -> None:
    session, _ = _session()

    listed = _call(session, "list_datasets")
    described = _call(session, "describe_dataset", dataset="inventory")

    for out in (listed, described):
        assert not out.is_error
        assert "location" in out.content and "number" in out.content
        assert "SECRET-SITE" not in out.content and "48" not in out.content
    assert json.loads(listed.content)[0]["name"] == "inventory"


def test_describe_unknown_dataset_is_an_error() -> None:
    session, _ = _session()

    assert _call(session, "describe_dataset", dataset="nope").is_error


def test_preview_report_query_is_not_shared_by_default_and_does_not_run() -> None:
    session, reader = _session()

    out = _call(session, "preview_report_query", query=QUERY)

    assert json.loads(out.content)["not_shared"] == "report_data"
    assert out.withheld == ("report_data",)
    assert reader.ran == []


def test_preview_report_query_with_opt_in_returns_capped_redacted_rows() -> None:
    session, reader = _session(report_data=True)

    out = _call(session, "preview_report_query", query=QUERY)

    data = json.loads(out.content)
    assert len(reader.ran) == 1
    assert data["total_rows"] == 120
    assert len(data["rows"]) == 100
    assert data["rows"][0]["location"] == "dc0"
    assert "hunter2hunter2" not in out.content
    assert "100 of 120" in data["note"]


def test_preview_report_query_reports_query_errors_to_the_model() -> None:
    session, reader = _session(report_data=True)

    async def bad(query):
        raise ReportQueryError("unknown field 'x'")

    reader.run_query = bad  # type: ignore[method-assign]

    out = _call(session, "preview_report_query", query=QUERY)

    assert out.is_error and "unknown field 'x'" in out.content


def test_preview_report_query_answers_are_pinned_per_reader_error() -> None:
    """The shared read maps each reader error to its exact answer (WP-12)."""
    denied, _ = _session(report_data=True, denied=True)
    out = _call(denied, "preview_report_query", query=QUERY)
    assert out.is_error
    assert out.content == (
        "You cannot read reports here (missing permission or the source is unavailable)."
    )

    session, reader = _session(report_data=True)

    async def bad(query):
        raise ReportQueryError("unknown field 'x'")

    reader.run_query = bad  # type: ignore[method-assign]
    out = _call(session, "preview_report_query", query=QUERY)
    assert out.is_error and out.content == "The query is invalid: unknown field 'x'"


def test_preview_report_query_rejects_invalid_input() -> None:
    session, _ = _session(report_data=True)

    assert _call(session, "preview_report_query", query={"dataset": "x", "bogus": 1}).is_error


def test_list_reports_shows_structure_without_opt_in() -> None:
    session, _ = _session()

    out = _call(session, "list_reports")

    assert "Per site" in out.content and "inventory" in out.content and not out.is_error


def _many_reports(count: int):
    async def list_reports(self, limit):
        return ReportListing(
            total=count,
            reports=[
                {"id": n, "name": f"Report {n}", "sections": [], "snapshots": []}
                for n in range(1, min(count, limit) + 1)
            ],
        )

    return list_reports


def test_list_reports_says_how_many_there_are_before_the_list() -> None:
    session, _ = _session()

    data = json.loads(_call(session, "list_reports").content)

    assert list(data) == ["total", "reports"]
    assert data["total"] == 1 and data["reports"][0]["name"] == "Fleet"


def test_list_reports_stops_at_fifty_and_counts_the_rest(monkeypatch) -> None:
    monkeypatch.setattr(FakeReportReader, "list_reports", _many_reports(70))
    session, _ = _session()

    data = json.loads(_call(session, "list_reports").content)

    assert list(data)[:3] == ["total", "note", "reports"]
    assert data["total"] == 70 and len(data["reports"]) == tools.MAX_REPORTS_LISTED == 50
    assert data["note"] == "20 more report(s) not shown; ask about one by name."
    assert data["reports"][-1]["id"] == 50


def test_exactly_fifty_reports_need_no_note(monkeypatch) -> None:
    monkeypatch.setattr(FakeReportReader, "list_reports", _many_reports(50))
    session, _ = _session()

    data = json.loads(_call(session, "list_reports").content)

    assert data["total"] == 50 and len(data["reports"]) == 50 and "note" not in data


def _snapshot_with(rows: int, *, truncated: bool) -> dict:
    result = RESULT.model_copy(update={"rows": RESULT.rows[:rows]}).model_dump(mode="json")
    entry = {**SNAPSHOT["content"]["sections"][0], "result": result, "truncated": truncated}
    return {**SNAPSHOT, "content": {**SNAPSHOT["content"], "sections": [entry]}}


def _results(monkeypatch, snapshot: dict) -> dict:
    async def get_snapshot(self, snapshot_id):
        return snapshot

    monkeypatch.setattr(FakeReportReader, "get_snapshot", get_snapshot)
    session, _ = _session(report_data=True)
    return json.loads(_call(session, "get_report_results", snapshot_id=7).content)["sections"][0]


def test_a_section_cut_by_its_query_limit_says_at_least(monkeypatch) -> None:
    section = _results(monkeypatch, _snapshot_with(30, truncated=True))

    assert "total_rows" not in section
    assert section["note"] == ("At least 30 stored rows (the query limit was reached); showing 30.")


def test_a_big_section_cut_by_its_query_limit_says_at_least_and_how_many_show(monkeypatch) -> None:
    section = _results(monkeypatch, _snapshot_with(120, truncated=True))

    assert section["note"] == (
        "At least 120 stored rows (the query limit was reached); showing 50."
    )


def test_a_complete_section_over_fifty_rows_keeps_its_count_and_note(monkeypatch) -> None:
    section = _results(monkeypatch, _snapshot_with(120, truncated=False))

    assert section["total_rows"] == 120
    assert section["note"] == "Showing 50 of 120 stored rows."


def test_a_small_complete_section_has_a_count_and_no_note(monkeypatch) -> None:
    section = _results(monkeypatch, _snapshot_with(5, truncated=False))

    assert section["total_rows"] == 5 and "note" not in section


def test_a_section_lists_its_count_and_note_before_its_rows(monkeypatch) -> None:
    section = _results(monkeypatch, _snapshot_with(120, truncated=False))

    keys = list(section)
    assert keys.index("total_rows") < keys.index("rows")
    assert keys.index("note") < keys.index("rows")


def test_the_rows_of_a_query_come_after_their_count_and_note() -> None:
    session, _ = _session(report_data=True)

    data = json.loads(_call(session, "preview_report_query", query=QUERY).content)

    keys = list(data)
    assert keys.index("total_rows") < keys.index("rows")
    assert keys.index("note") < keys.index("rows")


def test_get_report_results_is_gated() -> None:
    session, _ = _session()

    out = _call(session, "get_report_results", snapshot_id=7)

    assert json.loads(out.content)["not_shared"] == "report_data"


def test_get_report_results_with_opt_in() -> None:
    session, _ = _session(report_data=True)

    out = _call(session, "get_report_results", snapshot_id=7)

    data = json.loads(out.content)
    assert [s["id"] for s in data["sections"]] == ["s1", "s2"]
    assert len(data["sections"][0]["rows"]) == 50
    assert data["sections"][0]["total_rows"] == 120
    assert data["sections"][1]["error"] == "unknown dataset 'x'"
    assert "hunter2hunter2" not in out.content


def test_get_report_results_unknown_snapshot() -> None:
    session, _ = _session(report_data=True)

    assert _call(session, "get_report_results", snapshot_id=99).is_error


def test_propose_query_emits_a_proposal_without_needing_the_opt_in() -> None:
    session, reader = _session()

    out = _call(session, "propose_query", query=QUERY, summary="Devices per site")

    assert not out.is_error
    assert out.proposal is not None
    assert out.proposal["kind"] == "query"
    assert out.proposal["summary"] == "Devices per site"
    assert out.proposal["query"]["dataset"] == "inventory"
    assert reader.ran == []  # validated, never executed


def test_propose_query_with_an_invalid_query_goes_back_to_the_model() -> None:
    session, _ = _session()

    out = _call(session, "propose_query", query={**QUERY, "dataset": "nope"}, summary="x")

    assert out.is_error and out.proposal is None and "unknown dataset" in out.content


def test_access_denied_is_reported() -> None:
    session, _ = _session(report_data=True, denied=True)

    for name, args in (
        ("list_datasets", {}),
        ("list_reports", {}),
        ("preview_report_query", {"query": QUERY}),
        ("get_report_results", {"snapshot_id": 7}),
        ("propose_query", {"query": QUERY, "summary": "x"}),
    ):
        assert _call(session, name, **args).is_error, name


def test_preview_report_query_says_when_the_query_limit_itself_cut_the_result() -> None:
    session, reader = _session(report_data=True)

    async def limited(query):
        return QueryResult(columns=RESULT.columns, rows=RESULT.rows, truncated=True)

    reader.run_query = limited  # type: ignore[method-assign]

    data = json.loads(_call(session, "preview_report_query", query=QUERY).content)

    assert "total_rows" not in data
    assert data["rows_returned"] == 120
    assert "At least" in data["note"] and "limit" in data["note"]


def test_propose_query_allows_one_sort_key_only() -> None:
    session, _ = _session()
    two = [{"key": "a", "direction": "asc"}, {"key": "b", "direction": "desc"}]

    out = _call(session, "propose_query", query={**QUERY, "order_by": two}, summary="x")

    assert out.is_error and out.proposal is None and "one sort" in out.content


OUTLINE = {
    "name": "Fleet overview",
    "description": "Monthly",
    "sections": [
        {"title": "Per site", "query": QUERY, "presentation": "bar", "text": "Devices per site"},
        {"title": "All", "query": QUERY},
    ],
    "summary": "Two sections",
}


def test_propose_report_outline_numbers_the_sections_and_never_saves() -> None:
    session, reader = _session()

    out = _call(session, "propose_report_outline", **OUTLINE)

    assert not out.is_error and out.proposal is not None
    assert out.proposal["kind"] == "report_outline"
    assert out.proposal["name"] == "Fleet overview"
    sections = out.proposal["sections"]
    assert [s["id"] for s in sections] == ["s1", "s2"]
    assert sections[0]["presentation"] == "bar" and sections[1]["presentation"] == "table"
    assert sections[1]["text"] is None
    assert reader.ran == []


def test_propose_report_outline_rejects_a_bad_section_query_naming_the_section() -> None:
    session, _ = _session()
    bad = {**OUTLINE, "sections": [{"title": "Oops", "query": {**QUERY, "dataset": "nope"}}]}

    out = _call(session, "propose_report_outline", **bad)

    assert out.is_error and out.proposal is None
    assert "Oops" in out.content and "unknown dataset" in out.content


def test_propose_report_outline_needs_at_least_one_section() -> None:
    session, _ = _session()

    out = _call(session, "propose_report_outline", **{**OUTLINE, "sections": []})

    assert out.is_error and out.proposal is None


def test_propose_section_text_for_a_saved_section() -> None:
    session, _ = _session()

    out = _call(
        session, "propose_section_text", report_id=1, section_id="s1", text="New text", summary="x"
    )

    assert not out.is_error and out.proposal is not None
    assert out.proposal == {
        "kind": "section_text",
        "report_id": 1,
        "section_id": "s1",
        "section_title": "Per site",
        "text": "New text",
        "summary": "x",
    }


def test_propose_section_text_unknown_report_or_section_goes_back_to_the_model() -> None:
    session, _ = _session()

    missing_report = _call(
        session, "propose_section_text", report_id=9, section_id="s1", text="t", summary="x"
    )
    missing_section = _call(
        session, "propose_section_text", report_id=1, section_id="zz", text="t", summary="x"
    )

    assert missing_report.is_error and missing_report.proposal is None
    assert missing_section.is_error and "s1" in missing_section.content


def test_new_proposal_tools_report_denied_access() -> None:
    session, _ = _session(denied=True)

    assert _call(session, "propose_report_outline", **OUTLINE).is_error
    assert _call(
        session, "propose_section_text", report_id=1, section_id="s1", text="t", summary="x"
    ).is_error


def test_tool_schemas_have_no_dangling_references() -> None:
    session, _ = _session()

    for spec in session.toolbox.specs():
        text = json.dumps(spec.input_schema)
        assert "$ref" not in text and "$defs" not in text and "discriminator" not in text, spec.name


def test_db_reader_checks_reports_read(monkeypatch) -> None:
    import contextlib

    from services.ai_assistant import report_reader
    from services.auth.rbac_service import RBACService

    opened: list[object] = []

    @contextlib.contextmanager
    def fake_session():
        opened.append(object())
        yield object()

    monkeypatch.setattr(report_reader, "SessionLocal", fake_session)
    allowed = {"value": False}
    monkeypatch.setattr(RBACService, "has_permission", lambda self, *_a: allowed["value"])
    reader = report_reader.DbReportReader(1, "report_data")

    for call in (
        reader.catalog("report_data"),
        reader.list_reports(50),
        reader.get_snapshot(1),
        reader.validate_query(ReportQuery(dataset="x")),
        reader.run_query(ReportQuery(dataset="x")),
    ):
        try:
            asyncio.run(call)
        except ReportAccessError:
            continue
        raise AssertionError("expected ReportAccessError")
    assert len(opened) == 5  # a session per call, each closed by its context manager


# -- Nautobot rows on the Reports page (review: they bypassed the inventory/addresses switches) ----

NAUTOBOT_QUERY = {"source": "nautobot", "dataset": "devices", "select": ["device_name", "serial"]}


def test_preview_of_a_nautobot_dataset_needs_the_inventory_and_addresses_switches() -> None:
    for sharing in (
        SharingPolicy(report_data=True),  # report data alone is not enough
        SharingPolicy(report_data=True, inventory=True),  # serials need addresses too
    ):
        reader = FakeReportReader()
        session = build_reports_session(
            user_id=1,
            context=ReportsContext(surface="reports", source_id="report_data"),
            reader=reader,
            sharing=sharing,
        )
        out = _call(session, "preview_report_query", query=NAUTOBOT_QUERY)
        assert "not_shared" in out.content
        assert reader.ran == []


def test_preview_of_a_nautobot_dataset_works_with_both_switches() -> None:
    reader = FakeReportReader()
    session = build_reports_session(
        user_id=1,
        context=ReportsContext(surface="reports", source_id="report_data"),
        reader=reader,
        sharing=SharingPolicy(inventory=True, addresses=True),
    )
    out = _call(session, "preview_report_query", query=NAUTOBOT_QUERY)
    assert "not_shared" not in out.content
    assert len(reader.ran) == 1


def _nautobot_snapshot(select: list[str]) -> dict:
    section = {
        "id": "s1",
        "title": "Serials",
        "text": None,
        "presentation": "table",
        "query": {"source": "nautobot", "dataset": "devices", "select": select},
    }
    return {
        "id": 7,
        "name": "Nautobot report",
        "content": {
            "name": "N",
            "description": None,
            "sections": [
                {
                    "section": section,
                    "status": "ok",
                    "result": RESULT.model_dump(mode="json"),
                    "error": None,
                    "truncated": False,
                }
            ],
        },
    }


@pytest.mark.parametrize(
    ("sharing", "shown"),
    [
        (SharingPolicy(report_data=True), False),  # the report-data switch does not cover Nautobot
        (SharingPolicy(inventory=True), False),  # serials are an address-class field
        (SharingPolicy(inventory=True, addresses=True), True),
    ],
)
def test_a_stored_nautobot_snapshot_follows_the_nautobot_switches(sharing, shown) -> None:
    reader = FakeReportReader()
    reader.get_snapshot = lambda _id: _async(_nautobot_snapshot(["device_name", "serial"]))
    session = build_reports_session(
        user_id=1,
        context=ReportsContext(surface="reports", source_id="report_data"),
        reader=reader,
        sharing=sharing,
    )
    out = _call(session, "get_report_results", snapshot_id=7)
    assert ("dc1" in out.content) is shown
    assert ("not_shared" in out.content) is not shown


def test_a_mixed_snapshot_withholds_only_the_sections_the_switches_do_not_cover() -> None:
    snapshot = _nautobot_snapshot(["device_name", "serial"])
    stored = json.loads(json.dumps(SNAPSHOT["content"]["sections"][0]))
    stored["section"]["query"] = {"source": "report_data", "dataset": "inventory"}
    snapshot["content"]["sections"].append(stored)
    reader = FakeReportReader()
    reader.get_snapshot = lambda _id: _async(snapshot)
    session = build_reports_session(
        user_id=1,
        context=ReportsContext(surface="reports", source_id="report_data"),
        reader=reader,
        sharing=SharingPolicy(report_data=True),
    )
    sections = json.loads(_call(session, "get_report_results", snapshot_id=7).content)["sections"]
    assert sections[0]["not_shared"] == "inventory_data" and "rows" not in sections[0]
    assert sections[1]["rows"]  # the report-database section is shared


async def _async(value):
    return value


def test_the_reports_page_reader_does_not_leave_its_source(monkeypatch) -> None:
    import contextlib

    from services.ai_assistant import report_reader
    from services.auth.rbac_service import RBACService

    monkeypatch.setattr(report_reader, "SessionLocal", contextlib.nullcontext)
    monkeypatch.setattr(RBACService, "has_permission", lambda self, *_a: True)
    pinned = report_reader.DbReportReader(1, "report_data", pin_source=True)
    foreign = ReportQuery(source="nautobot", dataset="devices")

    for call in (pinned.run_query(foreign), pinned.validate_query(foreign)):
        with pytest.raises(ReportQueryError, match="works on the source 'report_data'"):
            asyncio.run(call)


# -- the Reports page on the Nautobot source (the assistant follows the picker) ------------


class SourceRecordingReader(FakeReportReader):
    def __init__(self) -> None:
        super().__init__()
        self.catalog_sources: list[str] = []

    async def catalog(self, source_id):
        self.catalog_sources.append(source_id)
        return CATALOG


def _nautobot_page(sharing: SharingPolicy):
    reader = SourceRecordingReader()
    session = build_reports_session(
        user_id=1,
        context=ReportsContext(surface="reports", source_id="nautobot"),
        reader=reader,
        sharing=sharing,
    )
    return session, reader


def test_the_catalog_of_the_selected_source_is_what_the_assistant_reads() -> None:
    session, reader = _nautobot_page(SharingPolicy())

    _call(session, "list_datasets")
    _call(session, "describe_dataset", dataset="inventory")

    assert reader.catalog_sources == ["nautobot", "nautobot"]


def test_a_nautobot_page_tells_the_model_what_that_source_is() -> None:
    session, _ = _nautobot_page(SharingPolicy())

    assert "Nautobot" in session.system
    assert "no history" in session.system
    assert "software_versions" in session.system
    # The report-database wording about collected facts does not describe this page.
    assert "only the catalog" in session.system


def test_a_nautobot_page_names_every_dataset_of_the_source() -> None:
    """The prompt may not list fewer datasets than the Nautobot report source offers."""
    from services.reports.sources.nautobot_source import NautobotReportSource

    session, _ = _nautobot_page(SharingPolicy())
    datasets = {d.name for d in NautobotReportSource(None).describe()}  # type: ignore[arg-type]

    assert datasets >= {"devices", "software_versions", "interfaces", "ip_addresses", "prefixes"}
    for name in datasets:
        assert name in session.system, name


def test_a_nautobot_page_says_which_switches_the_address_datasets_need() -> None:
    session, _ = _nautobot_page(SharingPolicy())

    assert "addresses" in session.system.split("This page is working on the Nautobot source")[1]
    assert "descriptions" in session.system


def test_the_data_line_names_the_switches_that_apply_to_nautobot() -> None:
    cases = [
        (SharingPolicy(report_data=True), "no Nautobot values (only the catalog)"),
        (SharingPolicy(inventory=True), "Nautobot device and software values"),
        (
            SharingPolicy(inventory=True, addresses=True),
            "Nautobot device and software values, serial numbers and addresses",
        ),
    ]
    for sharing, expected in cases:
        session, _ = _nautobot_page(sharing)
        assert f"Data the user shares with you: {expected}." in session.system


def test_the_report_database_page_keeps_its_wording() -> None:
    session, _ = _session(report_data=False)
    assert "no report values (only the catalog)" in session.system
    assert "Nautobot is the documented network" not in session.system
    session, _ = _session(report_data=True)
    assert "Data the user shares with you: report values." in session.system


def test_a_string_over_the_cap_is_cut_with_the_marker() -> None:
    session, reader = _session(report_data=True)

    async def long_rows(query):
        return RESULT.model_copy(update={"rows": [["L" * 600, "x", 1]]})

    reader.run_query = long_rows
    data = json.loads(_call(session, "preview_report_query", query=QUERY).content)
    assert data["rows"][0]["location"] == "L" * 500 + "…"


_LIMIT_NOTE = "Use group_by + metrics for exact totals, or add filters."


@pytest.mark.parametrize(
    ("rows", "truncated", "keys", "note"),
    [
        pytest.param(
            120,
            True,
            {"rows_returned": 120},
            f"At least 120 rows matched (the query limit was reached); showing 100. {_LIMIT_NOTE}",
            id="limit-and-cut",
        ),
        pytest.param(
            50,
            True,
            {"rows_returned": 50},
            f"At least 50 rows matched (the query limit was reached). {_LIMIT_NOTE}",
            id="limit-not-cut",
        ),
        pytest.param(
            120,
            False,
            {"total_rows": 120},
            "Showing 100 of 120 rows. Summarize (group_by + metrics) for exact totals instead of "
            "counting rows.",
            id="cut",
        ),
        pytest.param(50, False, {"total_rows": 50}, None, id="whole"),
    ],
)
def test_preview_report_query_counts_and_notes_are_pinned(rows, truncated, keys, note) -> None:
    """The reports copy of the query tail (AT9a-05 keeps it apart from the general copy)."""
    session, reader = _session(report_data=True)

    async def answer(query):
        return QueryResult(columns=RESULT.columns, rows=RESULT.rows[:rows], truncated=truncated)

    reader.run_query = answer  # type: ignore[method-assign]

    out = _call(session, "preview_report_query", query=QUERY)
    data = json.loads(out.content)

    assert {k: data[k] for k in ("rows_returned", "total_rows") if k in data} == keys
    assert data.get("note") == note
    assert len(data["rows"]) == min(rows, 100)
    assert out.truncated is (truncated or rows > 100)


def test_reading_a_snapshot_records_its_id_and_a_missing_one_does_not() -> None:
    session, _ = _session(report_data=True)

    _call(session, "get_report_results", snapshot_id=99)
    assert session.toolbox.audit_refs == set()

    _call(session, "get_report_results", snapshot_id=7)
    assert session.toolbox.audit_refs == {"report_snapshot:7"}


def test_a_denied_snapshot_read_records_nothing() -> None:
    session, _ = _session(report_data=True, denied=True)

    _call(session, "get_report_results", snapshot_id=7)

    assert session.toolbox.audit_refs == set()

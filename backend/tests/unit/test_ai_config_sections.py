"""Sections of a backed-up config for Ask the Net (get_config_section)."""

from __future__ import annotations

import asyncio
import json

import pytest
from _ai_helpers import InMemoryResultBackend, call_handler
from pydantic import ValidationError

from services.ai_assistant import config_backup as cb
from services.ai_assistant.config_sections import (
    outline,
    select_by_prefix,
    select_by_regex,
    select_by_topic,
    split_sections,
)
from services.ai_assistant.data_sharing import SharingPolicy
from services.ai_assistant.providers.base import ToolCall
from services.ai_assistant.redaction import Redactor
from services.ai_assistant.results.access import RESULT_STORE_KEY
from services.ai_assistant.results.store import ResultStore
from services.ai_assistant.tools import config_backup_tools as tools
from services.ai_assistant.tools.base import MAX_TOOL_OUTPUT_CHARS, Toolbox, ToolContext

CONFIG = """\
hostname LAB
!
banner motd ^C
router ospf 100 is not here
^C
!
interface GigabitEthernet0/0
 description uplink
 ip address 10.0.0.1 255.255.255.0
!
interface GigabitEthernet0/1
 shutdown
!
router ospf 100
 router-id 1.1.1.1
 network 10.0.0.0 0.0.0.255 area 0
!
router ospf 200 vrf RED
 router-id 2.2.2.2
!
router bgp 65000
 neighbor 10.0.0.2 remote-as 65001
 neighbor 10.0.0.2 password hunter2hunter2
!
ip route 0.0.0.0 0.0.0.0 10.0.0.254
ip routing
route-map RM permit 10
 match ip address 1
!
end
"""


def _headers(sections) -> list[str]:
    return [s.header for s in sections]


def test_split_keeps_children_and_text_and_line_numbers() -> None:
    sections = split_sections(CONFIG)
    ospf = select_by_prefix(sections, "router ospf 100")[0]

    assert ospf.text == ("router ospf 100\n router-id 1.1.1.1\n network 10.0.0.0 0.0.0.255 area 0")
    assert CONFIG.splitlines()[ospf.start_line - 1] == "router ospf 100"
    assert ospf.line_count == 3


def test_a_banner_is_one_section_and_its_text_is_not_a_header() -> None:
    sections = split_sections(CONFIG)

    assert not select_by_prefix(sections, "router ospf 100 is not")
    assert any(h.startswith("banner motd") for h in _headers(sections))
    assert len(select_by_prefix(sections, "router ospf")) == 2


def test_prefix_matches_at_a_word_boundary_and_ignores_case_and_spacing() -> None:
    sections = split_sections(CONFIG)

    assert _headers(select_by_prefix(sections, "ROUTER  OSPF 100")) == ["router ospf 100"]
    assert _headers(select_by_prefix(sections, "ip route")) == [
        "ip route 0.0.0.0 0.0.0.0 10.0.0.254"
    ]  # not "ip routing"
    # no whole-word match: falls back to a plain prefix
    assert len(select_by_prefix(sections, "router osp")) == 2
    assert _headers(select_by_prefix(sections, "interface Gig")) == [
        "interface GigabitEthernet0/0",
        "interface GigabitEthernet0/1",
    ]
    assert not select_by_prefix(sections, "router eigrp")


def test_a_whole_word_match_is_not_widened_by_the_fallback() -> None:
    sections = split_sections("router ospf 1000\n!\nrouter ospf 100\n!\n")

    assert _headers(select_by_prefix(sections, "router ospf 100")) == ["router ospf 100"]


def test_topics() -> None:
    sections = split_sections(CONFIG)

    assert _headers(select_by_topic(sections, "ospf")) == [
        "router ospf 100",
        "router ospf 200 vrf RED",
    ]
    assert set(_headers(select_by_topic(sections, "routing"))) == {
        "router ospf 100",
        "router ospf 200 vrf RED",
        "router bgp 65000",
        "ip route 0.0.0.0 0.0.0.0 10.0.0.254",
        "ip routing",
        "route-map RM permit 10",
    }


LAB_CONFIG = """\
aaa new-model
aaa authentication login default group tacacs+ local
username admin privilege 15 secret 9 abc
enable secret 9 def
tacacs server T1
 address ipv4 10.0.0.9
ip access-list extended MGMT
 permit tcp any any eq 22
access-list 10 permit 10.0.0.0 0.0.0.255
ip access-group-not-an-acl foo
interface Vlan1
 shutdown
interface Loopback0
 ip address 1.1.1.1 255.255.255.255
line con 0
 logging synchronous
line vty 0 4
 transport input ssh
hostname LAB
"""


def test_interfaces_access_lists_vty_lines_and_authentication_topics() -> None:
    sections = split_sections(LAB_CONFIG)

    assert _headers(select_by_topic(sections, "interfaces")) == [
        "interface Vlan1",
        "interface Loopback0",
    ]
    assert _headers(select_by_topic(sections, "access_lists")) == [
        "ip access-list extended MGMT",
        "access-list 10 permit 10.0.0.0 0.0.0.255",
    ]
    assert _headers(select_by_topic(sections, "vty_lines")) == ["line con 0", "line vty 0 4"]
    assert _headers(select_by_topic(sections, "authentication")) == [
        "aaa new-model",
        "aaa authentication login default group tacacs+ local",
        "username admin privilege 15 secret 9 abc",
        "enable secret 9 def",
        "tacacs server T1",
    ]


def test_regex_and_its_errors() -> None:
    sections = split_sections(CONFIG)

    assert len(asyncio.run(select_by_regex(sections, r"^interface Gig.*0/1$"))) == 1
    with pytest.raises(ValueError, match="invalid"):
        asyncio.run(select_by_regex(sections, "("))
    with pytest.raises(ValueError, match="longer"):
        asyncio.run(select_by_regex(sections, "a" * 300))


# AT9b-01: the header pattern is model-written. ``re`` holds the GIL while it matches, so a
# worker thread does not protect the event loop; the match runs in the killable child.
SLOW_HEADER_CONFIG = (
    "hostname LAB\n!\nip access-list extended " + "A" * 40 + "!\n permit ip any any\n!\n"
)
SLOW_PATTERN = r"^ip access-list extended (A+)+$"


def test_a_header_pattern_runs_in_the_killable_child(monkeypatch) -> None:
    from core import regex_isolated

    requests: list[dict] = []
    real = regex_isolated.run_regex

    async def recording(request, **kwargs):
        requests.append(request)
        return await real(request, **kwargs)

    monkeypatch.setattr("services.ai_assistant.config_sections.run_regex", recording)

    found = asyncio.run(select_by_regex(split_sections(CONFIG), r"^interface Gig.*0/1$"))

    assert [s.header for s in found] == ["interface GigabitEthernet0/1"]
    assert len(requests) == 1 and requests[0]["op"] == "match_any"
    assert requests[0]["patterns"] == [r"^interface Gig.*0/1$"]


def test_a_catastrophic_header_pattern_is_stopped_and_is_a_tool_error() -> None:
    out = _call(_ctx(SLOW_HEADER_CONFIG), header_regex=SLOW_PATTERN)

    assert out.is_error
    assert "took too long" in out.content and "starts_with" in out.content


def test_a_busy_regex_runner_is_a_tool_error_not_an_empty_answer(monkeypatch) -> None:
    from core.regex_isolated import RegexOutcome

    async def busy(request, **kwargs):
        return RegexOutcome(ok=False, error="The regular expression runner is busy")

    monkeypatch.setattr("services.ai_assistant.config_sections.run_regex", busy)

    out = _call(_ctx(CONFIG), header_regex="^interface")

    assert out.is_error and "sections_found" not in out.content


def test_outline_lists_headers_with_ranges() -> None:
    rows = outline(split_sections(CONFIG))

    assert {"header": "router ospf 100", "lines": "14-16", "line_count": 3} in rows


def test_xr_style_blocks_end_at_the_bang() -> None:
    xr = "router ospf 1\n area 0\n  interface Gi0/0/0/0\n  !\n !\n!\nrouter bgp 1\n !\n"

    ospf = select_by_prefix(split_sections(xr), "router ospf")[0]

    assert "router bgp" not in ospf.text and "interface Gi0/0/0/0" in ospf.text


# -- the tool -----------------------------------------------------------------------------------


class FakeReader:
    def __init__(self, text: str, *, truncated: bool = False) -> None:
        self.backup = cb.ConfigBackup(
            text,
            "backups",
            "2026-10-30T10:00:00+00:00",
            truncated=truncated,
            device_id="dev-1",
        )

    async def read(self, device, kind, repository):
        return self.backup


def _ctx(text: str, *, content: bool = True, truncated: bool = False) -> ToolContext:
    redactor = Redactor()
    redactor.add_known_secrets(("hunter2hunter2",))
    return ToolContext(
        user_id=7,
        redactor=redactor,
        extras={
            tools.CONFIG_READER_KEY: FakeReader(text, truncated=truncated),
            RESULT_STORE_KEY: ResultStore(InMemoryResultBackend()),
        },
        sharing=SharingPolicy(inventory=True, content=content),
    )


def _call(ctx: ToolContext, **kwargs):
    return call_handler(
        tools.build_config_backup_tools(), "get_config_section", ctx, device="LAB", **kwargs
    )


BIG = CONFIG + "".join(f"interface Loopback{n}\n description x{n}\n!\n" for n in range(2000))


def test_a_large_config_still_answers_a_section() -> None:
    out = _call(_ctx(BIG), starts_with="router ospf 100")
    data = json.loads(out.content)

    assert len(BIG) > tools.LARGE_CONFIG_CHARS
    assert data["sections_found"] == 1
    assert "router-id 1.1.1.1" in data["sections"][0]["text"]
    assert "handle" not in data and "not_shown" not in data


def test_the_section_text_is_redacted() -> None:
    out = _call(_ctx(CONFIG), topic="bgp")

    assert "hunter2hunter2" not in out.content
    assert "neighbor 10.0.0.2" in out.content


def test_no_selector_returns_the_outline() -> None:
    data = json.loads(_call(_ctx(CONFIG)).content)

    assert data["section_count"] > 5
    assert any(row["header"] == "router bgp 65000" for row in data["outline"])


def test_no_match_says_so() -> None:
    data = json.loads(_call(_ctx(CONFIG), starts_with="router eigrp").content)

    assert data["sections_found"] == 0


def test_an_answer_too_big_for_the_chat_lists_the_rest_and_keeps_a_download() -> None:
    ctx = _ctx(BIG)

    data = json.loads(_call(ctx, starts_with="interface Loopback").content)

    assert data["sections_truncated"] is True
    assert "truncated" not in data  # one key, one meaning (AT9b-04)
    assert "file_truncated" not in data
    assert data["not_shown"] and data["handle"].startswith("res_")
    stored = asyncio.run(ctx.extras[RESULT_STORE_KEY].get(7, data["handle"]))
    assert stored.kind == tools.HANDLE_KIND and stored.meta["no_paging"] is True
    assert "Loopback1999" in (stored.text or "")


# -- the answer is fitted to the output cap (AT9b-03) -------------------------------------------


def _through_the_choke_point(config: str, **kwargs):
    ctx = _ctx(config)
    box = Toolbox(tools.build_config_backup_tools(), ctx)
    call = ToolCall("1", "get_config_section", {"device": "LAB", **kwargs})
    return asyncio.run(box.execute(call)), ctx


def _interfaces(count: int, body: str) -> str:
    return CONFIG + "".join(
        f"interface GigabitEthernet1/0/{n}\n description {body}{n}\n switchport mode access\n!\n"
        for n in range(count)
    )


def test_a_chassis_sized_answer_is_valid_json_under_the_cap_with_its_handle() -> None:
    out, _ = _through_the_choke_point(
        _interfaces(400, "uplink to the access layer "), topic="interfaces"
    )

    data = json.loads(out.content)  # the choke point did not cut into it
    assert len(out.content) <= MAX_TOOL_OUTPUT_CHARS
    assert data["sections_truncated"] is True
    assert data["handle"].startswith("res_")
    assert 0 < len(data["not_shown"]) <= tools.OUTLINE_MAX_ENTRIES
    assert data["sections_found"] >= 400


def test_the_not_shown_list_says_when_it_is_cut_too() -> None:
    out, _ = _through_the_choke_point(
        _interfaces(400, "uplink to the access layer "), topic="interfaces"
    )

    data = json.loads(out.content)
    omitted = data["sections_found"] - len(data["sections"])
    assert len(data["not_shown"]) < omitted
    assert f"Only the first {len(data['not_shown'])} are listed" in data["note"]
    assert "the download has all of them" in data["note"]


def test_many_tiny_sections_do_not_overflow_the_answer() -> None:
    config = CONFIG + "".join(f"interface Loopback{n}\n!\n" for n in range(3000))

    out, _ = _through_the_choke_point(config, starts_with="interface Loopback")

    data = json.loads(out.content)
    assert len(out.content) <= MAX_TOOL_OUTPUT_CHARS
    assert data["handle"].startswith("res_") and data["sections_truncated"] is True
    assert 5 < len(data["not_shown"]) <= tools.OUTLINE_MAX_ENTRIES


def test_the_handle_and_the_note_come_before_the_long_lists() -> None:
    out, _ = _through_the_choke_point(_interfaces(400, "uplink "), topic="interfaces")

    keys = list(json.loads(out.content))
    assert keys.index("handle") < keys.index("sections") < keys.index("not_shown")
    assert keys.index("note") < keys.index("sections")


def test_one_section_full_of_escapes_is_cut_until_it_fits() -> None:
    quoted = "ip access-list extended BIG\n" + "".join(
        ' remark "\\' + '"\\' * 40 + '"\n' for _ in range(200)
    )  # every character doubles as JSON
    out, _ = _through_the_choke_point(
        CONFIG + quoted + "!\n", starts_with="ip access-list extended BIG"
    )

    data = json.loads(out.content)
    assert len(out.content) <= MAX_TOOL_OUTPUT_CHARS
    assert data["sections"][0]["text"].endswith("…[cut]")
    assert data["handle"].startswith("res_")


def test_the_stored_part_remembers_what_was_asked_for() -> None:
    out, ctx = _through_the_choke_point(
        _interfaces(400, "uplink "), starts_with="interface Gigabit"
    )

    handle = json.loads(out.content)["handle"]
    stored = asyncio.run(ctx.extras[RESULT_STORE_KEY].get(7, handle))
    assert stored.meta["part"] == "interface Gigabit"
    assert stored.meta["device"] == "LAB"


def test_the_outline_says_when_it_lists_only_the_first_sections() -> None:
    many = CONFIG + "".join(f"interface Loopback{n}\n!\n" for n in range(400))

    long = json.loads(_through_the_choke_point(many)[0].content)
    short = json.loads(_through_the_choke_point(CONFIG)[0].content)

    assert long["outline_cut"] is True
    assert len(long["outline"]) == tools.OUTLINE_MAX_ENTRIES
    assert short["outline_cut"] is False


def test_an_answer_that_fits_is_not_marked_as_cut() -> None:
    out, _ = _through_the_choke_point(CONFIG, starts_with="router ospf 100")

    data = json.loads(out.content)
    assert "sections_truncated" not in data and "handle" not in data
    assert "not_shown" not in data and "note" not in data


# -- a file the reader cut (WP-8, AT9b-04) ------------------------------------------------------

_FILE_CUT = "The file is longer than the size limit; only the start is available."


def test_a_section_read_from_a_cut_file_says_the_file_was_cut() -> None:
    data = json.loads(_call(_ctx(CONFIG, truncated=True), starts_with="router bgp").content)

    assert data["sections_found"] == 1
    assert data["file_truncated"] == _FILE_CUT


def test_no_match_in_a_cut_file_is_not_a_claim_that_it_is_not_configured() -> None:
    data = json.loads(_call(_ctx(CONFIG, truncated=True), starts_with="router eigrp").content)

    assert data["sections_found"] == 0
    assert data["file_truncated"] == _FILE_CUT
    assert "after the cut may be missing" in data["note"]


def test_the_outline_of_a_cut_file_says_so() -> None:
    data = json.loads(_call(_ctx(CONFIG, truncated=True)).content)

    assert data["file_truncated"] == _FILE_CUT


def test_a_whole_file_has_no_file_truncated_key_in_any_section_answer() -> None:
    ctx = _ctx(CONFIG)

    for kwargs in ({}, {"starts_with": "router bgp"}, {"starts_with": "router eigrp"}):
        assert "file_truncated" not in json.loads(_call(ctx, **kwargs).content)


@pytest.mark.parametrize("cut", [False, True])
def test_the_part_kept_for_download_is_partial_when_the_file_was_cut(cut: bool) -> None:
    ctx = _ctx(BIG, truncated=cut)

    data = json.loads(_call(ctx, starts_with="interface Loopback").content)

    stored = asyncio.run(ctx.extras[RESULT_STORE_KEY].get(7, data["handle"]))
    assert stored.partial is cut
    assert ("file_truncated" in data) is cut


def test_invalid_regex_is_a_tool_error() -> None:
    out = _call(_ctx(CONFIG), header_regex="(")

    assert out.is_error


def test_needs_the_content_opt_in() -> None:
    out = _call(_ctx(CONFIG, content=False), topic="ospf")

    assert "router-id" not in out.content


def test_only_one_selector_is_allowed() -> None:
    with pytest.raises(ValidationError):
        _call(_ctx(CONFIG), topic="ospf", starts_with="router ospf")


def test_an_interface_is_found_under_another_spelling_of_its_name() -> None:
    config = (
        "hostname LAB\n!\ninterface Port-channel51\n description uplink\n!\ninterface Vlan10\n!\n"
    )
    sections = split_sections(config)

    for typed in ("interface Po51", "interface port-channel 51", "interface Port-channel51"):
        found = tools._select_by_prefix_any_spelling(sections, typed)
        assert [s.header for s in found] == ["interface Port-channel51"], typed
    assert tools._select_by_prefix_any_spelling(sections, "interface Po52") == []
    assert tools._select_by_prefix_any_spelling(sections, "router ospf 1") == []


def test_a_whole_interface_name_never_falls_back_to_a_longer_one() -> None:
    config = (
        "interface Port-channel510\n!\ninterface Port-channel51.100\n!\n"
        "interface GigabitEthernet1/0/10\n!\ninterface Ethernet1/5\n!\n"
    )
    sections = split_sections(config)

    assert tools._select_by_prefix_any_spelling(sections, "interface Po51") == []
    assert tools._select_by_prefix_any_spelling(sections, "interface Gi1/0/1") == []
    found = tools._select_by_prefix_any_spelling(sections, "interface Et1/5")
    assert [s.header for s in found] == ["interface Ethernet1/5"]


def test_a_part_of_an_interface_name_keeps_the_prefix_match() -> None:
    sections = split_sections("interface Loopback0\n!\ninterface Loopback10\n!\n")

    found = tools._select_by_prefix_any_spelling(sections, "interface Loopback")

    assert [s.header for s in found] == ["interface Loopback0", "interface Loopback10"]


def test_a_section_read_records_the_device_id_not_the_typed_name() -> None:
    ctx = _ctx(CONFIG)

    _call(ctx, topic="bgp")

    assert ctx.audit_refs == {"config:dev-1"}

"""WP-15 rest: what the sent input schemas repeat on every request (D6-d, D6-e).

D6-e: a field that most tools of a family share (the Batfish target, the ACI source, the run id)
has one short description, defined once; where the names come from is said once in the family's
prompt block, not in every field.
"""

from __future__ import annotations

from typing import Any

from services.ai_assistant.prompts import BATFISH_PROMPT
from services.ai_assistant.tools import batfish_inputs
from services.ai_assistant.tools.aci_tools import build_aci_tools
from services.ai_assistant.tools.batfish_tools import build_batfish_tools
from services.ai_assistant.tools.device_name_tools import build_device_name_tools
from services.ai_assistant.tools.run_tools import RUN_VIEWER_TOOLS
from tests.unit.test_ai_tool_naming import _every_tool_object


def _property(schema: dict[str, Any], name: str) -> dict[str, Any] | None:
    return schema.get("properties", {}).get(name)


def _descriptions(tools: Any, name: str) -> set[str]:
    found = set()
    for tool in tools:
        prop = _property(tool.spec.input_schema, name)
        if prop is not None:
            found.add(prop["description"])
    return found


def test_the_batfish_target_fields_share_one_short_text() -> None:
    tools = [*build_batfish_tools(), *build_device_name_tools()]
    assert _descriptions(tools, "snapshot") == {batfish_inputs.SNAPSHOT_DESCRIPTION}
    assert _descriptions(tools, "source_id") == {batfish_inputs.SOURCE_ID_DESCRIPTION}
    # get_device_name_matches takes an optional network and says so; every other tool needs one.
    assert _descriptions(build_batfish_tools(), "network") == {batfish_inputs.NETWORK_DESCRIPTION}
    for text in (
        batfish_inputs.NETWORK_DESCRIPTION,
        batfish_inputs.SNAPSHOT_DESCRIPTION,
        batfish_inputs.SOURCE_ID_DESCRIPTION,
    ):
        assert len(text) <= 50, text
        assert "list_batfish_" not in text, text


def test_the_prompt_says_where_the_batfish_names_come_from() -> None:
    assert "start with list_batfish_networks, then list_batfish_snapshots" in BATFISH_PROMPT
    assert "leave out the snapshot to use the newest" in BATFISH_PROMPT


def test_the_aci_source_and_the_run_id_have_one_short_text() -> None:
    (aci,) = _descriptions(build_aci_tools(), "source")
    (run_id,) = _descriptions(RUN_VIEWER_TOOLS, "run_id")

    assert aci == "ACI source id; omit to search every source"
    assert run_id == "Run id; omit for the open run"


def test_no_field_text_sent_with_ten_tools_is_long() -> None:
    """The texts D6-e shortened stay short: a field description that at least ten tools send is
    paid ten times on every request."""
    counts: dict[str, int] = {}
    seen: set[int] = set()
    for tool in _every_tool_object():
        if id(tool) in seen:
            continue
        seen.add(id(tool))
        for prop in tool.spec.input_schema.get("properties", {}).values():
            text = prop.get("description")
            if isinstance(text, str):
                counts[text] = counts.get(text, 0) + 1
    assert {t: n for t, n in counts.items() if n >= 10 and len(t) > 50} == {}

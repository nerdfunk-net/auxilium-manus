"""WP-15 rest: what the sent input schemas repeat on every request (D6-d, D6-e).

D6-d: an optional field (not in ``required``) is sent without its ``{"type": "null"}`` branch and
without ``"default": null``; pydantic still accepts null, so nothing the model sends is refused.

D6-e: a field that most tools of a family share (the Batfish target, the ACI source, the run id)
has one short description, defined once; where the names come from is said once in the family's
prompt block, not in every field.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from services.ai_assistant.prompts import BATFISH_PROMPT
from services.ai_assistant.tools import batfish_inputs
from services.ai_assistant.tools.aci_tools import build_aci_tools
from services.ai_assistant.tools.base import Tool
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


# -- D6-d: no null branch for an optional field ---------------------------------------------------


class _Inner(BaseModel):
    note: str | None = None


class _Sample(BaseModel):
    plain: str | None = None
    bounded: int | None = Field(default=None, ge=1, description="How many")
    required_nullable: str | None
    either: int | str | None = None
    nested: _Inner | None = None
    with_default: str | None = "x"


def _sent(model: type[BaseModel]) -> dict[str, Any]:
    return Tool("t", "d", model, _never).spec.input_schema


async def _never(_ctx: Any, _args: Any) -> Any:
    raise AssertionError


def test_an_optional_field_is_sent_without_its_null_branch() -> None:
    props = _sent(_Sample)["properties"]

    assert props["plain"] == {"type": "string"}
    assert props["bounded"] == {"type": "integer", "minimum": 1, "description": "How many"}
    assert props["either"] == {"anyOf": [{"type": "integer"}, {"type": "string"}]}
    assert props["nested"]["properties"]["note"] == {"type": "string"}
    assert props["with_default"] == {"type": "string", "default": "x"}


def test_a_required_field_keeps_null() -> None:
    schema = _sent(_Sample)

    assert schema["required"] == ["required_nullable"]
    assert schema["properties"]["required_nullable"] == {
        "anyOf": [{"type": "string"}, {"type": "null"}]
    }


def test_validation_still_accepts_null() -> None:
    sample = _Sample.model_validate(
        {"plain": None, "bounded": None, "required_nullable": None, "nested": {"note": None}}
    )

    assert sample.plain is None and sample.nested is not None and sample.nested.note is None


def _optional_nulls(node: Any, path: str = "") -> list[str]:
    """Paths of a non-required property that still offers null or says "default": null."""
    found: list[str] = []
    if isinstance(node, dict):
        required = set(node.get("required", []))
        for name, prop in (node.get("properties") or {}).items():
            if name not in required and isinstance(prop, dict):
                if {"type": "null"} in prop.get("anyOf", []) or (
                    "default" in prop and prop["default"] is None
                ):
                    found.append(f"{path}.{name}")
        for key, value in node.items():
            found += _optional_nulls(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, item in enumerate(node):
            found += _optional_nulls(item, f"{path}[{index}]")
    return found


def test_no_tool_on_any_surface_sends_a_null_branch_for_an_optional_field() -> None:
    found = {
        tool.name: paths
        for tool in _every_tool_object()
        if (paths := _optional_nulls(tool.spec.input_schema))
    }
    assert found == {}

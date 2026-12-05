"""A stored result remembers the permissions that produced it and re-checks them (D2-a)."""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path

from _ai_helpers import InMemoryResultBackend, tool_context

from services.ai_assistant.data_sharing import DataClass, SharingPolicy
from services.ai_assistant.results import permissions as perms
from services.ai_assistant.results.access import (
    PERMISSION_CHECK_KEY,
    RESULT_STORE_KEY,
    load_stored_result,
)
from services.ai_assistant.results.store import ResultStore, StoredResult
from services.ai_assistant.tools.base import ToolOutput

ALL = SharingPolicy(inventory=True, addresses=True, content=True)
ROOT = Path(__file__).resolve().parents[2] / "services" / "ai_assistant"


def _store() -> ResultStore:
    return ResultStore(InMemoryResultBackend())


def _put(store: ResultStore, **kw) -> str:
    base = {
        "kind": "t",
        "data_classes": frozenset({DataClass.CONTENT}),
        "rows": [{"a": 1}],
        "permissions": frozenset({"sources.batfish:query"}),
    }
    base.update(kw)
    return asyncio.run(store.put(1, StoredResult(**base)))


def test_the_permissions_survive_the_store() -> None:
    store = _store()
    handle = _put(store, permissions=frozenset({"netmiko:execute", "git.files:read"}))

    stored = asyncio.run(store.get(1, handle))

    assert stored is not None
    assert stored.permissions == frozenset({"netmiko:execute", "git.files:read"})


def test_an_entry_without_permissions_reads_as_none_required() -> None:
    backend = InMemoryResultBackend()
    store = ResultStore(backend)
    handle = _put(store, permissions=frozenset())
    key = f"manus-ai-result:1:{handle}"
    data = json.loads(backend.get(key))
    data.pop("permissions")
    backend.set(key, json.dumps(data), 60)

    stored = asyncio.run(store.get(1, handle))

    assert stored is not None and stored.permissions == frozenset()


def _ctx(store: ResultStore, check=None):
    extras = {RESULT_STORE_KEY: store}
    if check is not None:
        extras[PERMISSION_CHECK_KEY] = check
    return tool_context(extras, sharing=ALL)


def test_a_read_is_refused_once_the_producing_permission_is_gone() -> None:
    store = _store()
    handle = _put(store)
    asked: list[frozenset[str]] = []

    async def lost(required: frozenset[str]) -> bool:
        asked.append(required)
        return False

    out = asyncio.run(load_stored_result(_ctx(store, lost), handle))

    assert isinstance(out, ToolOutput) and out.is_error
    assert "no longer" in out.content
    assert asked == [frozenset({"sources.batfish:query"})]


def test_a_read_works_while_the_permission_is_held() -> None:
    store = _store()
    handle = _put(store)

    async def held(required: frozenset[str]) -> bool:
        return True

    out = asyncio.run(load_stored_result(_ctx(store, held), handle))

    assert isinstance(out, StoredResult)


def test_a_result_that_needs_no_permission_asks_nobody() -> None:
    store = _store()
    handle = _put(store, permissions=frozenset())

    async def never(required: frozenset[str]) -> bool:
        raise AssertionError("must not be asked")

    assert isinstance(asyncio.run(load_stored_result(_ctx(store, never), handle)), StoredResult)


def test_the_data_switch_is_still_checked_first() -> None:
    store = _store()
    handle = _put(store, data_classes=frozenset({DataClass.ADDRESSES}))
    ctx = tool_context({RESULT_STORE_KEY: store}, sharing=SharingPolicy(content=True))

    out = asyncio.run(load_stored_result(ctx, handle))

    assert isinstance(out, ToolOutput) and "not_shared" in out.content


# -- every producer says what it needs -------------------------------------------------------------


def _calls_without_permissions() -> list[str]:
    bad = []
    for path in sorted(ROOT.rglob("*.py")):
        if path.name in {"store.py", "result_publish.py"}:
            continue  # the definitions; their callers are checked
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in {"StoredResult", "publish_table", "publish_text"}
                and not any(k.arg == "permissions" for k in node.keywords)
            ):
                bad.append(f"{path.relative_to(ROOT)}:{node.lineno} {node.func.id}")
    return bad


def test_every_producer_of_a_stored_result_declares_its_permissions() -> None:
    assert _calls_without_permissions() == []


def test_the_permission_names_are_resource_action_pairs() -> None:
    for group in (
        perms.BATFISH,
        perms.DEVICE_OUTPUT,
        perms.CONFIG_BACKUP,
        perms.FILE_COMPARE,
    ):
        assert group and all(p.count(":") == 1 for p in group)


def test_a_diff_needs_the_permissions_of_both_tables() -> None:
    from _ai_helpers import allow_all_permissions

    from services.ai_assistant.tools.diff_tool import DIFF_RESULTS_TOOL
    from services.ai_assistant.tools.envelope import PREVIEW_ROWS

    store = _store()
    rows = [{"k": i, "v": i} for i in range(PREVIEW_ROWS + 5)]
    changed = [{"k": i, "v": i + 1} for i in range(PREVIEW_ROWS + 5)]
    a = _put(store, rows=rows, permissions=frozenset({"sources.batfish:query"}))
    b = _put(store, rows=changed, permissions=frozenset({"netmiko:execute"}))
    ctx = _ctx(store, allow_all_permissions)

    args = DIFF_RESULTS_TOOL.input_model(handle_a=a, handle_b=b, key=["k"])
    out = asyncio.run(DIFF_RESULTS_TOOL.handler(ctx, args))

    handle = json.loads(out.content)["handle"]
    stored = asyncio.run(store.get(1, handle))
    assert stored is not None
    assert stored.permissions == {"sources.batfish:query", "netmiko:execute"}


# Which permission group each producing module names (a diff computes its own union).
EXPECTED_GROUPS = {
    "tools/batfish_tools.py": {"BATFISH"},
    "tools/neighbor_tools.py": {"BATFISH", "DEVICE_OUTPUT"},
    "tools/bgp_learn_tools.py": {"DEVICE_OUTPUT"},
    "tools/interface_error_tools.py": {"DEVICE_OUTPUT"},
    "tools/interface_utilization_tools.py": {"DEVICE_OUTPUT"},
    "tools/config_backup_tools.py": {"CONFIG_BACKUP"},
    "tools/file_compare_tools.py": {"FILE_COMPARE"},
    "device_exec_service.py": {"DEVICE_OUTPUT"},
    "parse_service.py": {"DEVICE_OUTPUT"},
}


def _groups_named(relative: str) -> set[str]:
    tree = ast.parse((ROOT / relative).read_text())
    return {
        k.value.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        for k in node.keywords
        if k.arg == "permissions" and isinstance(k.value, ast.Name)
    }


def test_each_producer_names_the_permission_group_of_what_it_reads() -> None:
    for relative, expected in EXPECTED_GROUPS.items():
        assert _groups_named(relative) == expected, relative

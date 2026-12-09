from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from checkmk_sync import service
from checkmk_sync.mapping_config import configure, get_config_service
from checkmk_sync.priority_rule_evaluator import PriorityRuleEvaluator, load_priority_rules
from tests.test_service import DEVICE

SRC = Path(__file__).parent / "fixtures" / "mapping"


def cond(key, value, field=None):
    item = {"type": "condition", "key": key, "value": value}
    if field:
        item["field"] = field
    return item


def mapping_with(
    tmp_path: Path, rules_yaml: str | None, extra: dict[str, str] | None = None
) -> Path:
    """A copy of the example mapping; ``rules_yaml=None`` leaves priority_rules.yaml out."""
    target = tmp_path / "m"
    ignore = shutil.ignore_patterns("priority_rules.yaml") if rules_yaml is None else None
    shutil.copytree(SRC, target, ignore=ignore)
    if rules_yaml is not None:
        (target / "checkmk" / "priority_rules.yaml").write_text(rules_yaml, encoding="utf-8")
    for name, text in (extra or {}).items():
        (target / "checkmk" / name).write_text(text, encoding="utf-8")
    return target


def test_no_rules_file_means_no_rules(tmp_path: Path) -> None:
    configure(mapping_with(tmp_path, None))
    assert load_priority_rules() == []
    assert PriorityRuleEvaluator().find_matching_rule(DEVICE) is None


def test_first_matching_rule_wins_and_its_file_is_used(tmp_path: Path) -> None:
    rules = """
rules:
  - filename: first.yaml
    expression: [{type: condition, key: role, value: server}]
  - filename: second.yaml
    expression: [{type: condition, key: role, value: NETWORK}]
"""
    second = (SRC / "checkmk" / "checkmk.yaml").read_text().replace("/network/", "/special/")
    configure(mapping_with(tmp_path, rules, {"second.yaml": second}))
    rule = PriorityRuleEvaluator().find_matching_rule(DEVICE)
    assert rule is not None and rule.filename == "second.yaml"
    normalized = service.normalize(DEVICE)
    assert normalized["folder"].startswith("/special/")
    assert normalized["internal"]["matched_rule"]["filename"] == "second.yaml"


def test_a_missing_rule_file_falls_back_to_the_default(tmp_path: Path) -> None:
    rules = (
        "rules:\n  - {filename: gone.yaml, expression: "
        "[{type: condition, key: role, value: network}]}\n"
    )
    configure(mapping_with(tmp_path, rules))
    assert service.normalize(DEVICE)["internal"]["matched_rule"]["is_default"] is True


@pytest.mark.parametrize(
    "text", ["rules: 5\n", "rules: [1]\n", "rules: [{filename: a.yaml, expression: x}]\n"]
)
def test_a_bad_rules_file_is_an_error(tmp_path: Path, text: str) -> None:
    configure(mapping_with(tmp_path, text))
    with pytest.raises(ValueError, match="priority_rules.yaml"):
        load_priority_rules()


def evaluate(expression, device=DEVICE):
    return PriorityRuleEvaluator()._evaluate_expression(device, expression)


def test_conditions() -> None:
    d = {**DEVICE, "tags": [{"name": "Core"}]}
    assert evaluate([cond("role", "network")], d)
    assert evaluate([cond("status", "active")], d)
    assert evaluate([cond("location", "berlin")], d)
    assert evaluate([cond("platform", "IOS")], d)
    assert evaluate([cond("manufacturer", "cisco")], d)
    assert evaluate([cond("device_type", "c9300")], d)
    assert evaluate([cond("custom_field", "lab", "net")], d)
    assert not evaluate([cond("custom_field", "lab")], d)
    assert evaluate([cond("tag", "core")], d) and not evaluate([cond("tag", "other")], d)
    assert evaluate([cond("ip_prefix", "10.1.0.0/16")], d)
    assert not evaluate([cond("ip_prefix", "192.168.0.0/16")], d)
    assert not evaluate([cond("ip_prefix", "garbage")], d)
    assert not evaluate([cond("unknown", "x")], d)
    assert not evaluate([])


def test_connectors_run_left_to_right() -> None:
    yes, no = cond("role", "network"), cond("role", "server")
    assert evaluate([no, {"type": "connector", "operator": "or"}, yes])
    assert not evaluate([no, {"type": "connector", "operator": "and"}, yes])


def test_load_config_file_refuses_paths(tmp_path: Path) -> None:
    configure(mapping_with(tmp_path, None))
    for name in ("../x.yaml", "", ".hidden", "a/b.yaml"):
        with pytest.raises(FileNotFoundError):
            get_config_service().load_config_file(name)

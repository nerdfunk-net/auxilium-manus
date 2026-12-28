"""Save-independent checks of a compare step that takes its network from a run parameter."""

from __future__ import annotations

from typing import Any

import pytest

from services.workflow.network_param_validation import network_param_findings

_KIND = "batfish-compare-snapshots"
_OK = {"batfish_source_id": "lab", "network_source": "run_param", "network_param": "net"}
_DECLARED = [{"name": "net", "type": "string", "required": True}]


def _codes(config: dict[str, Any], attributes: list[dict[str, Any]] | None) -> list[str]:
    return [f.code for f in network_param_findings("n1", _KIND, config, attributes)]


def test_a_complete_step_has_no_finding() -> None:
    assert _codes(_OK, _DECLARED) == []


@pytest.mark.parametrize("config", [{}, {"network_source": "fixed", "network_param": ""}])
def test_fixed_mode_is_not_checked(config) -> None:
    assert _codes(config, []) == []


@pytest.mark.parametrize(
    ("config", "attributes", "code"),
    [
        ({**_OK, "network_param": " "}, _DECLARED, "network_param_missing"),
        ({**_OK, "batfish_source_id": ""}, _DECLARED, "network_param_without_source"),
        (_OK, [], "network_param_not_declared"),
        (_OK, [{"name": "net", "type": "number"}], "network_param_not_declared"),
        ({**_OK, "network_source": "RUN_PARAM"}, _DECLARED, "network_source_invalid"),
    ],
)
def test_a_step_that_could_only_fail_is_reported(config, attributes, code) -> None:
    assert _codes(config, attributes) == [code]


def test_declaration_is_not_checked_when_the_run_inputs_are_unknown() -> None:
    assert _codes(_OK, None) == []


def test_other_step_kinds_are_ignored() -> None:
    assert (
        network_param_findings("n1", "batfish-routing-table", {**_OK, "network_param": ""}, [])
        == []
    )

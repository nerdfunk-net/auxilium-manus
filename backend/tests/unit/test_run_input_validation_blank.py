"""A required string run input must not be blank."""

from __future__ import annotations

import pytest

from services.execution.run_input_validation import RunInputValidationError, resolve_run_inputs


@pytest.mark.parametrize("value", ["", "   "])
def test_required_string_rejects_a_blank_value(value) -> None:
    with pytest.raises(RunInputValidationError, match="net: required"):
        resolve_run_inputs([{"name": "net", "type": "string", "required": True}], {"net": value})


def test_optional_string_accepts_a_blank_value() -> None:
    attrs = [{"name": "net", "type": "string", "required": False}]
    assert resolve_run_inputs(attrs, {"net": ""}) == {"net": ""}

"""The ``attributes`` run input: the answers of a step's "Ask at run" fields."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from models.workflow_context import Capability, DeviceContext, DeviceStatus, WorkflowContext
from models.workflows import StaticAttributeDef
from services.execution.run_input_validation import RunInputValidationError, resolve_run_inputs
from services.execution.schedule_service import ScheduleService
from services.workflow_context.run_inputs import seed_run_input_bag
from services.workflow_context.secret_fields import redact_secrets_in_data

DECLARED = [{"name": "node-1", "type": "attributes", "required": False}]


def test_an_answer_mapping_is_kept_with_its_types() -> None:
    answers = {
        "role": "Core",
        "tags": ["a"],
        "device_type": {"model": "m"},
        "custom_fields": {"flag": False, "count": 0, "note": None},
    }
    assert resolve_run_inputs(DECLARED, {"node-1": answers}) == {"node-1": answers}


def test_a_tenant_answer_is_a_name_not_an_id() -> None:
    answers = {"tenant": "Acme"}
    assert resolve_run_inputs(DECLARED, {"node-1": answers}) == {"node-1": answers}
    with pytest.raises(RunInputValidationError, match="node-1"):
        resolve_run_inputs(DECLARED, {"node-1": {"tenant": UUID_ANSWER}})


UUID_ANSWER = "0f5c8a3e-1b2d-4c6e-9a7f-123456789abc"


def test_no_answers_leaves_the_input_out() -> None:
    assert resolve_run_inputs(DECLARED, {}) == {}


@pytest.mark.parametrize(
    "value",
    [
        "role=Core",
        {"interfaces": []},
        {"custom_fields": ["a"]},
        {"custom_fields": {"x": {"__am_sealed__": True, "ct": "c"}}},
    ],
)
def test_anything_else_is_refused(value: object) -> None:
    with pytest.raises(RunInputValidationError, match="node-1"):
        resolve_run_inputs(DECLARED, {"node-1": value})


def test_it_takes_no_default() -> None:
    with pytest.raises(ValidationError, match="default"):
        StaticAttributeDef(name="node-1", type="attributes", default={"role": "x"})


UUID = "0f5c8a3e-1b2d-4c6e-9a7f-123456789abc"


def _deep(levels: int) -> dict:
    node: dict = {}
    for _ in range(levels):
        node = {"a": node}
    return node


@pytest.mark.parametrize(
    "value",
    [
        {"role": {"id": UUID}},
        {"role": UUID},
        {"location": ["Berlin"]},
        {"serial": {"a": 1}},
        {"tags": "a,b"},
        {"tags": {"a": 1}},
        {"tags": [UUID]},
        {"device_type": "C9300"},
        {"device_type": {"id": UUID}},
        {"device_type": {"model": UUID}},
        {"device_type": {"manufacturer": "Cisco"}},
        {"device_type": {"manufacturer": {"id": UUID}}},
        {"custom_fields": {"x": _deep(5000)}},
        {"custom_fields": {"x": "a" * 70_000}},
        {"custom_fields": {"token": "***REDACTED***"}},
    ],
)
def test_a_value_of_the_wrong_shape_is_refused(value: dict) -> None:
    with pytest.raises(RunInputValidationError, match="node-1"):
        resolve_run_inputs(DECLARED, {"node-1": value})


def test_blank_values_and_half_a_device_type_are_accepted() -> None:
    answers = {
        "role": None,
        "position": 12,
        "tags": [],
        "device_type": {"model": ""},
        "custom_fields": {"doc": {"a": [1, {"b": None}]}},
    }
    assert resolve_run_inputs(DECLARED, {"node-1": answers}) == {"node-1": answers}


def test_an_edited_schedule_keeps_values_the_api_showed_redacted() -> None:
    stored = {"node-1": {"role": "r", "custom_fields": {"token": "t-123", "x": [{"token": "u"}]}}}
    echoed = redact_secrets_in_data(stored)
    assert echoed["node-1"]["custom_fields"]["token"] == "***REDACTED***"
    workflow = SimpleNamespace(static_attributes=DECLARED)
    kept = ScheduleService._keep_stored_secrets(workflow, echoed, stored)
    assert kept == stored
    changed = {"node-1": {"custom_fields": {"token": "new"}}}
    assert ScheduleService._keep_stored_secrets(workflow, changed, stored) == changed


def test_answers_are_not_copied_into_the_devices_run_input_bag() -> None:
    device = DeviceContext(
        id="d", name="d", hostname="d", source="list", capabilities={Capability.IDENTITY},
        status=DeviceStatus.OK,
    )
    context = WorkflowContext(run_id="1", workflow_id="1", devices={"d": device})
    sealed = {"__am_sealed__": True, "v": 2, "ct": "c"}
    seeded = seed_run_input_bag(
        context, {"node-1": {"role": "x"}, "site": "lab", "key": sealed}
    )
    assert seeded.devices["d"].attribute_bags["run_input"] == {"site": "lab", "key": sealed}
    assert seed_run_input_bag(context, {"node-1": {"role": "x"}}) is context

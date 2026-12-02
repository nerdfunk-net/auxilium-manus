"""The shared input types (tools/inputs.py) and the catalogues' VRF check accept the same names."""

from __future__ import annotations

import pytest
from pydantic import TypeAdapter, ValidationError

from services.ai_assistant.tools.file_compare_tools import CompareFileInput
from services.ai_assistant.tools.inputs import DeviceName, Ipv4, Name, VrfName
from services.ai_assistant.tools.nautobot_tools import ListDevicesInput
from services.ai_assistant.vocab import DEVICE_FILTER_FIELDS, VRF_NAME

VRF = TypeAdapter(VrfName)
DEVICE = TypeAdapter(DeviceName)


@pytest.mark.parametrize("name", ["default", "MGMT", "cust_a.1-b", "v" * 32])
def test_a_good_vrf_passes_the_input_and_the_catalogue(name: str) -> None:
    assert VRF.validate_python(f"  {name} ") == name
    assert VRF_NAME.fullmatch(name)


@pytest.mark.parametrize("name", ["", "v" * 33, "a b", "a;b", "vrf/1", "ä"])
def test_a_bad_vrf_fails_the_input_and_the_catalogue(name: str) -> None:
    with pytest.raises(ValidationError):
        VRF.validate_python(name)
    assert not VRF_NAME.fullmatch(name)


@pytest.mark.parametrize("name", ["LAB", "lab-1.local_zz", "d" * 100])
def test_a_good_device_name_passes(name: str) -> None:
    assert DEVICE.validate_python(f" {name}  ") == name


@pytest.mark.parametrize("name", ["", "d" * 101, "lab:1", "lab/1", "a b", "lab;rm"])
def test_a_bad_device_name_fails(name: str) -> None:
    with pytest.raises(ValidationError):
        DEVICE.validate_python(name)


def test_an_ipv4_input_is_stripped_and_bounded() -> None:
    assert TypeAdapter(Ipv4).validate_python(" 192.0.2.1 ") == "192.0.2.1"
    with pytest.raises(ValidationError):
        TypeAdapter(Ipv4).validate_python("1" * 16)


def test_a_filter_name_is_stripped_and_bounded() -> None:
    adapter = TypeAdapter(Name)

    assert adapter.validate_python("  Core ") == "Core"
    assert adapter.validate_python("n" * 200) == "n" * 200
    for bad in ("", "   ", "n" * 201):
        with pytest.raises(ValidationError):
            adapter.validate_python(bad)


def test_both_device_filter_inputs_declare_every_filter_field() -> None:
    for model in (ListDevicesInput, CompareFileInput):
        assert set(DEVICE_FILTER_FIELDS) <= set(model.model_fields), model.__name__
        for field in DEVICE_FILTER_FIELDS:
            assert model.model_fields[field].annotation == (Name | None), (model.__name__, field)


def test_the_filter_fields_of_the_file_comparison_are_exactly_the_shared_ones() -> None:
    named = {
        f for f, info in CompareFileInput.model_fields.items() if info.annotation == (Name | None)
    }

    assert named - {"repository"} == set(DEVICE_FILTER_FIELDS)

"""Tests for workflow_steps.common.batfish_node_names."""

from __future__ import annotations

import pytest

from workflow_steps.common.batfish_node_names import batfish_node_name


@pytest.mark.parametrize(
    ("device_name", "short", "expected"),
    [
        ("LAB.local.zz", True, "lab"),
        ("  Lab.Local.ZZ ", True, "lab"),
        ("LAB.local.zz", False, "lab.local.zz"),
        ("sw-core", True, "sw-core"),
        ("10.0.0.1", True, "10.0.0.1"),
        (".odd", True, ".odd"),
    ],
)
def test_batfish_node_name(device_name: str, short: bool, expected: str) -> None:
    assert batfish_node_name(device_name, short_hostname=short) == expected

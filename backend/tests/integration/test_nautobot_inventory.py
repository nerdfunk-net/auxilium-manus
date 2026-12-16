"""Area 1 — Nautobot inventory service against the lab instance.

All read-only. Expected values come from ``tests/nautobot-baseline.yaml``: the
three lab devices. Count assertions are pinned to the *baseline-named subset* of
the live results via ``_seeded_only``, so a drift in those devices fails the
test and an extra hand-made device does not.

Requires: a reachable Nautobot at ``NAUTOBOT_HOST`` holding the baseline devices,
and ``ALLOW_LOOPBACK_SOURCE_URLS=true`` (Nautobot is on loopback).
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
import yaml

import service_factory
from models.sources_nautobot import LogicalCondition, LogicalOperation
from services.nautobot.common.exceptions import NautobotAPIError
from tests.integration.helpers import env as env_helpers
from tests.integration.helpers.aio import run as arun

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("require_nautobot")]

_BASELINE_FILE = Path(__file__).resolve().parents[1] / "nautobot-baseline.yaml"


# --------------------------------------------------------------------------- #
# Baseline parser
# --------------------------------------------------------------------------- #
class Baseline:
    def __init__(self, devices: list[dict]) -> None:
        self.devices = devices
        self.names = {d["name"] for d in devices}

    def by(self, *, status=None, tag=None, location=None) -> list[dict]:
        result = self.devices
        if status is not None:
            result = [d for d in result if d.get("status") == status]
        if tag is not None:
            result = [d for d in result if tag in (d.get("tags") or [])]
        if location is not None:
            result = [d for d in result if d.get("location") == location]
        return result

    def count(self, **kw) -> int:
        return len(self.by(**kw))


@pytest.fixture(scope="session")
def baseline() -> Baseline:
    if not _BASELINE_FILE.is_file():
        pytest.skip(f"{_BASELINE_FILE} missing")
    data = yaml.safe_load(_BASELINE_FILE.read_text())
    return Baseline(data.get("devices") or [])


# --------------------------------------------------------------------------- #
# Live Nautobot source service (nautobot_app / nautobot_credentials: conftest)
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="session")
def credentials(nautobot_credentials):
    return nautobot_credentials


@pytest.fixture(scope="session")
def source_service(nautobot_app, credentials):
    return service_factory.build_nautobot_source_service(credentials, db=None)


def _op(
    field: str, value: str, *, operator: str = "equals", op_type: str = "AND"
) -> LogicalOperation:
    return LogicalOperation(
        operation_type=op_type,
        conditions=[LogicalCondition(field=field, operator=operator, value=value)],
    )


def _seeded_only(devices, baseline: Baseline):
    """Live results minus any device the operator added beyond the seeded
    baseline, so count assertions stay pinned to nautobot-baseline.yaml."""
    return [d for d in devices if d.name in baseline.names]


# --------------------------------------------------------------------------- #
# Tests
# --------------------------------------------------------------------------- #
def test_connection(nautobot_app, credentials) -> None:
    status = arun(nautobot_app.test_connection(credentials))
    assert isinstance(status, dict)


def test_preview_all_devices(source_service, baseline) -> None:
    devices, _ = arun(source_service.preview_inventory([]))
    assert len(baseline.devices) == 3
    seeded = _seeded_only(devices, baseline)
    assert len(seeded) == 3
    assert {d.name for d in seeded} == baseline.names


def test_filter_by_status_active(source_service, baseline) -> None:
    devices, _ = arun(source_service.preview_inventory([_op("status", "Active")]))
    seeded = _seeded_only(devices, baseline)
    assert len(seeded) == baseline.count(status="Active") == 3
    sample = seeded[0]
    assert sample.id and sample.name is not None
    assert sample.primary_ip4
    assert hasattr(sample, "status")


def test_filter_by_status_without_match_is_empty(source_service, baseline) -> None:
    devices, _ = arun(source_service.preview_inventory([_op("status", "Offline")]))
    assert _seeded_only(devices, baseline) == []


@pytest.mark.parametrize("tag", ["lab", "Production", "Staging"])
def test_filter_by_tag(source_service, baseline, tag) -> None:
    # The lab devices carry only "lab"; the other two tags exist in Nautobot but match none of them.
    devices, _ = arun(source_service.preview_inventory([_op("tag", tag)]))
    assert len(_seeded_only(devices, baseline)) == baseline.count(tag=tag)


def test_filter_by_location(source_service, baseline) -> None:
    devices, _ = arun(source_service.preview_inventory([_op("location", "CityA")]))
    assert len(_seeded_only(devices, baseline)) == baseline.count(location="CityA") == 3


@pytest.mark.parametrize("tag", ["lab", "Staging"])
def test_and_composition(source_service, baseline, tag) -> None:
    op = LogicalOperation(
        operation_type="AND",
        conditions=[
            LogicalCondition(field="status", operator="equals", value="Active"),
            LogicalCondition(field="tag", operator="equals", value=tag),
        ],
    )
    devices, _ = arun(source_service.preview_inventory([op]))
    expected = [
        d
        for d in baseline.devices
        if d.get("status") == "Active" and tag in (d.get("tags") or [])
    ]
    assert len(_seeded_only(devices, baseline)) == len(expected)


def test_negation_via_not_equals(source_service, baseline) -> None:
    # A lone top-level NOT operation returns nothing by design (preview_inventory
    # only *subtracts* a NOT from a preceding positive set). Negation as a single
    # filter is expressed with the not_equals operator.
    devices, _ = arun(
        source_service.preview_inventory([_op("status", "Offline", operator="not_equals")])
    )
    assert len(_seeded_only(devices, baseline)) == baseline.count(status="Active") == 3


def test_resolve_devices_by_ids(source_service, baseline) -> None:
    all_devices, _ = arun(source_service.preview_inventory([_op("status", "Active")]))
    ids = [d.id for d in _seeded_only(all_devices, baseline)]
    assert len(ids) == 3
    resolved = arun(source_service.resolve_devices_by_ids(ids))
    assert sorted(d.id for d in resolved) == sorted(ids)


def test_device_that_does_not_exist(source_service) -> None:
    """A device id Nautobot does not know is dropped by a bulk read and refused by a detail read."""
    missing = str(uuid.uuid4())

    assert arun(source_service.resolve_devices_by_ids([missing])) == []
    with pytest.raises(ValueError, match="not found in Nautobot"):
        arun(source_service.get_device_details(missing))
    with pytest.raises(ValueError, match="not found in Nautobot"):
        arun(source_service.get_device_attributes(missing, ["custom_fields"]))
    assert arun(source_service.search_devices_by_name("itest-does-not-exist")) == []


def test_search_devices_by_name(source_service) -> None:
    devices = arun(source_service.search_devices_by_name("lab-2"))
    assert [d.name for d in devices] == ["lab-2.local.zz"]


def test_get_device_details_and_attributes(source_service, baseline) -> None:
    devices, _ = arun(source_service.preview_inventory([_op("status", "Active")]))
    device_id = devices[0].id

    details = arun(source_service.get_device_details(device_id))
    assert "name" in details

    # list_of_attributes takes attribute-GROUP keys; CFs land nested under
    # attrs["custom_fields"] (see attribute_bag.attributes_from_detail).
    attrs = arun(source_service.get_device_attributes(device_id, ["custom_fields"]))
    assert isinstance(attrs, dict) and attrs
    assert {"net", "checkmk_site"} & set(attrs.get("custom_fields", {}))


def test_custom_fields_catalog(source_service) -> None:
    fields = arun(source_service.get_custom_fields())
    assert any(f.get("name") == "net" or f.get("key") == "net" for f in fields)

    # get_field_values only supports fields with a dedicated endpoint; "net" is a
    # free-form CF in this lab ("No endpoint defined for field: net"). Assert the
    # call is well-formed rather than a specific value set.
    values = arun(source_service.get_field_values("net"))
    assert isinstance(values, list)
    flat = {v.get("value") or v.get("label") for v in values}
    if flat:
        assert {"netA", "netB", "lab"} & flat


def test_bad_token_raises(nautobot_app) -> None:
    cfg = env_helpers.nautobot()
    bad = service_factory.credentials_from_connection(cfg.url, "deadbeef" * 5, verify_ssl=False)
    bad_service = service_factory.build_nautobot_source_service(bad, db=None)
    with pytest.raises(NautobotAPIError):
        arun(bad_service.preview_inventory([]))


@pytest.mark.skipif(not env_helpers.redis_configured(), reason="Redis not configured")
def test_bulk_device_cache_refresh(credentials, nautobot_app, baseline) -> None:
    import core.database as db_mod

    session = db_mod.SessionLocal()
    try:
        svc = service_factory.build_nautobot_source_service(credentials, db=session)
        written = arun(svc.refresh_bulk_device_cache())
        # Caches every device Nautobot returns: the three lab devices plus any added by hand.
        assert written >= len(baseline.devices) == 3
    finally:
        session.close()

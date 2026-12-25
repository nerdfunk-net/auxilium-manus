"""Tests for services/sources/nautobot/query_service.py + live_query_mixin.py."""

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import fakeredis

from services.cache.redis_cache_service import RedisCacheService
from services.nautobot.credentials import NautobotCredentials
from services.sources.nautobot.live_query_mixin import _resolve_location_filter_arg
from services.sources.nautobot.query_service import NautobotSourceQueryService

_CREDS = NautobotCredentials(url="http://nb.test", token="tok")


def _gql_device(did: str, name: str, **over) -> dict:
    d = {
        "id": did,
        "name": name,
        "serial": "SN",
        "_custom_field_data": {"site_code": "NYC"},
        "primary_ip4": {"address": "10.0.0.1/24"},
        "status": {"name": "Active"},
        "device_type": {"model": "C9300", "manufacturer": {"name": "Cisco"}},
        "role": {"name": "leaf"},
        "location": {"name": "dc1"},
        "tags": [{"name": "prod"}],
        "platform": {"name": "ios", "network_driver": "ios"},
    }
    d.update(over)
    return d


class LiveQueryPureHelperTests(unittest.TestCase):
    def test_resolve_location_filter_arg(self) -> None:
        # Exact match only: Nautobot's devices() has `location` and `location__n`, and
        # there is deliberately no name-contains variant.
        self.assertEqual(_resolve_location_filter_arg(True), "location__n: $location_filter")
        self.assertEqual(_resolve_location_filter_arg(False), "location: $location_filter")
        for negation in (True, False):
            arg = _resolve_location_filter_arg(negation)
            self.assertNotIn("__ic", arg)
            self.assertNotIn("contains", arg)


def _cache() -> RedisCacheService:
    fake = fakeredis.FakeStrictRedis(decode_responses=True)
    with patch("services.cache.redis_cache_service.redis.from_url", return_value=fake):
        return RedisCacheService("redis://localhost:6379/0", key_prefix="test-cache")


def _seed(svc: NautobotSourceQueryService, devices: list[dict]) -> None:
    """Write already-flattened cache dicts the way ``refresh_bulk_cache`` lays them out."""
    devices = [{"tenant": None, **d} for d in devices]  # the writer stores every key
    indexes: dict[str, dict[str, list[str]]] = {}
    for field in ("role", "status", "device_type", "manufacturer", "platform"):
        index: dict[str, list[str]] = {}
        for d in devices:
            if d.get(field):
                index.setdefault(d[field], []).append(d["id"])
        indexes[svc._index_key(field)] = index
    assert svc._cache_service is not None
    svc._cache_service.replace_hashes(
        {svc._bulk_cache_key: {d["id"]: d for d in devices}, **indexes}, ttl_seconds=60
    )


_QUERY_LOGGER = "services.sources.nautobot.query_service"


def _service(graphql=None, cache=None) -> NautobotSourceQueryService:
    nautobot = MagicMock()
    nautobot.graphql_query = AsyncMock(return_value=graphql or {"data": {"devices": []}})
    return NautobotSourceQueryService(nautobot, _CREDS, cache, bulk_ttl=60)


class ParseTests(unittest.TestCase):
    def test_parse_device_from_cache(self) -> None:
        dev = _service()._parse_device_from_cache(
            {
                "id": "a",
                "name": "r1",
                "tags": ["x"],
                "manufacturer": "Cisco",
                "custom_fields": {"site_code": "NYC"},
            }
        )
        self.assertEqual(dev.id, "a")
        self.assertEqual(dev.tags, ["x"])
        self.assertEqual(dev.custom_fields, {"site_code": "NYC"})

    def test_parse_device_from_cache_defaults_missing_custom_fields(self) -> None:
        dev = _service()._parse_device_from_cache({"id": "a", "name": "r1"})
        self.assertEqual(dev.custom_fields, {})

    def test_parse_device_data_full_and_minimal(self) -> None:
        parsed = _service()._parse_device_data([_gql_device("a", "r1"), {"id": "b"}])
        self.assertEqual(parsed[0].manufacturer, "Cisco")
        self.assertEqual(parsed[0].platform_network_driver, "ios")
        self.assertEqual(parsed[0].custom_fields, {"site_code": "NYC"})
        self.assertEqual(parsed[1].id, "b")
        self.assertIsNone(parsed[1].status)
        self.assertEqual(parsed[1].custom_fields, {})


class CachedDeviceListTests(unittest.IsolatedAsyncioTestCase):
    async def test_cache_hit_parses_and_memoises(self) -> None:
        svc = _service(cache=_cache())
        _seed(svc, [{"id": "a", "name": "r1"}])
        with patch.object(
            svc._cache_service, "hvals_json", wraps=svc._cache_service.hvals_json
        ) as hvals:
            first = await svc._get_all_devices_cached()
            second = await svc._get_all_devices_cached()
        self.assertEqual(first[0].id, "a")
        self.assertIs(first, second)
        hvals.assert_called_once()

    async def test_cache_miss_falls_back_to_live(self) -> None:
        svc = _service(graphql={"data": {"devices": [_gql_device("a", "r1")]}}, cache=_cache())
        devices = await svc._get_all_devices_cached()
        self.assertEqual(devices[0].id, "a")

    async def test_redis_error_falls_back_to_live(self) -> None:
        cache = MagicMock()
        cache.hvals_json.side_effect = RuntimeError("redis down")
        svc = _service(graphql={"data": {"devices": [_gql_device("a", "r1")]}}, cache=cache)
        devices = await svc._get_all_devices_cached()
        self.assertEqual(len(devices), 1)

    async def test_live_fallback_with_a_cache_logs_a_warning_with_the_count(self) -> None:
        svc = _service(graphql={"data": {"devices": [_gql_device("a", "r1")]}}, cache=_cache())
        with self.assertLogs(_QUERY_LOGGER, level="WARNING") as logs:
            await svc._get_all_devices_cached()
        self.assertEqual(len(logs.records), 1)
        self.assertIn("1 devices in", logs.output[0])
        self.assertIn(svc._bulk_cache_key, logs.output[0])

    async def test_unreadable_cache_also_logs_the_live_fetch(self) -> None:
        cache = MagicMock()
        cache.hvals_json.side_effect = RuntimeError("redis down")
        svc = _service(graphql={"data": {"devices": [_gql_device("a", "r1")]}}, cache=cache)
        with self.assertLogs(_QUERY_LOGGER, level="WARNING") as logs:
            await svc._get_all_devices_cached()
        self.assertTrue(any("Fetched all devices live" in line for line in logs.output))

    async def test_no_warning_when_caching_is_off_or_the_cache_hits(self) -> None:
        off = _service(graphql={"data": {"devices": [_gql_device("a", "r1")]}})
        with self.assertNoLogs(_QUERY_LOGGER, level="WARNING"):
            await off._get_all_devices_cached()
        warm = _service(cache=_cache())
        _seed(warm, [{"id": "a", "name": "r1"}])
        with self.assertNoLogs(_QUERY_LOGGER, level="WARNING"):
            await warm._get_all_devices_cached()

    async def test_refresh_bulk_cache_without_cache_returns_zero(self) -> None:
        self.assertEqual(await _service().refresh_bulk_cache(), 0)

    async def test_refresh_bulk_cache_writes_payload(self) -> None:
        cache = _cache()
        svc = _service(graphql={"data": {"devices": [_gql_device("a", "r1")]}}, cache=cache)
        count = await svc.refresh_bulk_cache()
        self.assertEqual(count, 1)
        self.assertEqual([d["id"] for d in cache.hvals_json(svc._bulk_cache_key) or []], ["a"])


class CacheFilterMethodTests(unittest.IsolatedAsyncioTestCase):
    def _svc_with_devices(self, devices: list[dict]) -> NautobotSourceQueryService:
        svc = _service(cache=_cache())
        _seed(svc, devices)
        return svc

    async def test_by_name_exact_and_contains_and_empty(self) -> None:
        svc = self._svc_with_devices(
            [{"id": "a", "name": "core-rtr"}, {"id": "b", "name": "edge-rtr"}]
        )
        self.assertEqual(await svc._query_devices_by_name(""), [])
        exact = await svc._query_devices_by_name("core-rtr")
        self.assertEqual([d.id for d in exact], ["a"])
        contains = await svc._query_devices_by_name("rtr", use_contains=True)
        self.assertEqual({d.id for d in contains}, {"a", "b"})

    async def test_by_role_match_and_negation(self) -> None:
        svc = self._svc_with_devices(
            [{"id": "a", "name": "x", "role": "leaf"}, {"id": "b", "name": "y", "role": "spine"}]
        )
        self.assertEqual([d.id for d in await svc._query_devices_by_role("leaf")], ["a"])
        self.assertEqual(
            [d.id for d in await svc._query_devices_by_role("leaf", use_negation=True)], ["b"]
        )
        self.assertEqual(await svc._query_devices_by_role(""), [])

    async def test_by_status_tag_platform_has_primary(self) -> None:
        svc = self._svc_with_devices(
            [
                {
                    "id": "a",
                    "name": "x",
                    "status": "Active",
                    "tags": ["t1"],
                    "platform": "ios",
                    "primary_ip4": "10.0.0.1/24",
                },
                {"id": "b", "name": "y", "status": "Planned", "tags": [], "platform": "eos"},
            ]
        )
        self.assertEqual([d.id for d in await svc._query_devices_by_status("Active")], ["a"])
        self.assertEqual([d.id for d in await svc._query_devices_by_tag("t1")], ["a"])
        self.assertEqual([d.id for d in await svc._query_devices_by_platform("eos")], ["b"])
        self.assertEqual([d.id for d in await svc._query_devices_by_has_primary("true")], ["a"])
        self.assertEqual([d.id for d in await svc._query_devices_by_has_primary("false")], ["b"])

    async def test_by_devicetype_and_manufacturer_negation(self) -> None:
        svc = self._svc_with_devices(
            [
                {"id": "a", "name": "x", "device_type": "C9300", "manufacturer": "Cisco"},
                {"id": "b", "name": "y", "device_type": "QFX", "manufacturer": "Juniper"},
            ]
        )
        self.assertEqual([d.id for d in await svc._query_devices_by_devicetype("C9300")], ["a"])
        self.assertEqual(
            [d.id for d in await svc._query_devices_by_devicetype("C9300", use_negation=True)],
            ["b"],
        )
        self.assertEqual([d.id for d in await svc._query_devices_by_manufacturer("Juniper")], ["b"])
        self.assertEqual(await svc._query_devices_by_manufacturer(""), [])

    async def test_by_custom_field_exact_contains_multiselect_and_empty(self) -> None:
        svc = self._svc_with_devices(
            [
                {"id": "a", "name": "x", "custom_fields": {"site_code": "NYC-01"}},
                {"id": "b", "name": "y", "custom_fields": {"site_code": "LAX-01"}},
                {"id": "c", "name": "z", "custom_fields": {"site_code": ["NYC-01", "BOS-01"]}},
                {"id": "d", "name": "w", "custom_fields": {}},
            ]
        )
        self.assertEqual(
            [d.id for d in await svc._query_devices_by_custom_field("cf_site_code", "NYC-01")],
            ["a", "c"],
        )
        self.assertEqual(
            [
                d.id
                for d in await svc._query_devices_by_custom_field(
                    "cf_site_code", "nyc", use_contains=True
                )
            ],
            ["a", "c"],
        )
        self.assertEqual(await svc._query_devices_by_custom_field("cf_site_code", ""), [])
        self.assertEqual(await svc._query_devices_by_custom_field("", "NYC-01"), [])


class LiveQueryMixinMethodTests(unittest.IsolatedAsyncioTestCase):
    async def test_location_query_empty_and_parsed(self) -> None:
        svc = _service(graphql={"data": {"devices": [_gql_device("a", "r1")]}})
        self.assertEqual(await svc._query_devices_by_location(""), [])
        devices = await svc._query_devices_by_location("dc1")
        self.assertEqual(devices[0].id, "a")

    async def test_ip_prefix_query_dedups_devices(self) -> None:
        dev = _gql_device("a", "r1")
        payload = {
            "data": {
                "prefixes": [
                    {
                        "ip_addresses": [
                            {"interface_assignments": [{"interface": {"device": dev}}]},
                            {"interface_assignments": [{"interface": {"device": dev}}]},
                        ]
                    }
                ]
            }
        }
        svc = _service(graphql=payload)
        devices = await svc._query_devices_by_ip_prefix("10.0.0.0/24 Global")
        self.assertEqual([d.id for d in devices], ["a"])

    async def test_ip_prefix_query_errors_return_empty(self) -> None:
        svc = _service(graphql={"errors": [{"message": "bad"}]})
        self.assertEqual(await svc._query_devices_by_ip_prefix("10.0.0.0/24"), [])

    async def test_primary_prefix_query(self) -> None:
        dev = _gql_device("a", "r1")
        payload = {"data": {"ip_addresses": [{"address": "10.0.0.1/24", "primary_ip4_for": [dev]}]}}
        svc = _service(graphql=payload)
        devices = await svc._query_devices_by_primary_prefix("10.0.0.0/24")
        self.assertEqual([d.id for d in devices], ["a"])


if __name__ == "__main__":
    unittest.main()

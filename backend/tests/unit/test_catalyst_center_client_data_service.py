"""Wired clients from Catalyst Center: request shape, paging and normalisation (mocked client)."""

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, MagicMock

from services.catalyst_center.client_data_service import (
    CLIENTS_QUERY_PATH,
    PAGE_LIMIT,
    CatalystCenterClientDataService,
)
from services.catalyst_center.common.exceptions import (
    CatalystCenterAPIError,
    CatalystCenterValidationError,
)


def _row(mac: str = "AA:BB:CC:DD:EE:01", **extra: object) -> dict[str, object]:
    """A client shaped like the published ``Wired`` view example of ``clients/query``."""
    return {
        "id": mac,
        "macAddress": mac,
        "ipv4Address": "10.0.0.5",
        "ipv6Addresses": [],
        "connection": {"vlanId": "10"},
        "connectedNetworkDevice": {
            "connectedNetworkDeviceId": "dev-1",
            "connectedNetworkDeviceName": "sw1",
            "interfaceName": "GigabitEthernet1/0/3",
        },
        "username": "alice",
        **extra,
    }


def _service(*pages: object) -> tuple[CatalystCenterClientDataService, MagicMock]:
    client = MagicMock()
    client.request = AsyncMock(side_effect=[{"response": page} for page in pages])
    service = CatalystCenterClientDataService(client, MagicMock(), clock=lambda: 1_000_000.0)
    return service, client


class RequestShapeTests(unittest.IsolatedAsyncioTestCase):
    async def test_posts_a_connected_wired_query_for_the_switch_id(self) -> None:
        service, client = _service([_row()])
        await service.get_wired_clients("dev-1", lookback_hours=2)
        args, kwargs = client.request.call_args
        self.assertEqual(args[1:], ("POST", CLIENTS_QUERY_PATH))
        body = kwargs["json"]
        self.assertEqual(body["views"], ["Wired"])
        self.assertEqual(body["endTime"], 1_000_000_000)
        self.assertEqual(body["startTime"], 1_000_000_000 - 2 * 3_600_000)
        self.assertEqual(
            body["filters"],
            [
                {"key": "connectedNetworkDeviceId", "operator": "eq", "value": "dev-1"},
                {"key": "type", "operator": "eq", "value": "Wired"},
                {"key": "connectionStatus", "operator": "eq", "value": "connected"},
            ],
        )
        self.assertEqual(body["page"], {"limit": PAGE_LIMIT, "offset": 1})

    async def test_rejects_bad_input_before_any_request(self) -> None:
        service, client = _service()
        for device_id, hours in (("", 24), ("a/b", 24), ("dev-1", 0), ("dev-1", 169)):
            with self.subTest(device_id=device_id, hours=hours):
                with self.assertRaises(CatalystCenterValidationError):
                    await service.get_wired_clients(device_id, lookback_hours=hours)
        client.request.assert_not_called()


class PagingTests(unittest.IsolatedAsyncioTestCase):
    async def test_pages_until_a_short_page(self) -> None:
        full = [_row(f"aa:bb:cc:dd:{i // 256:02x}:{i % 256:02x}") for i in range(PAGE_LIMIT)]
        service, client = _service(full, [_row("aa:bb:cc:dd:ff:ff")])
        clients = await service.get_wired_clients("dev-1", lookback_hours=24)
        self.assertEqual(len(clients), PAGE_LIMIT + 1)
        offsets = [call.kwargs["json"]["page"]["offset"] for call in client.request.call_args_list]
        self.assertEqual(offsets, [1, PAGE_LIMIT + 1])

    async def test_empty_response_is_no_clients(self) -> None:
        service, _ = _service([])
        self.assertEqual(await service.get_wired_clients("dev-1", lookback_hours=24), ())

    async def test_unexpected_body_is_an_error(self) -> None:
        client = MagicMock()
        client.request = AsyncMock(return_value={"response": {"oops": 1}})
        service = CatalystCenterClientDataService(client, MagicMock())
        with self.assertRaises(CatalystCenterAPIError):
            await service.get_wired_clients("dev-1", lookback_hours=24)

    async def test_endless_pages_stop_with_an_error(self) -> None:
        full = [_row()] * PAGE_LIMIT
        client = MagicMock()
        client.request = AsyncMock(return_value={"response": full})
        service = CatalystCenterClientDataService(client, MagicMock())
        with self.assertRaisesRegex(CatalystCenterAPIError, "more than"):
            await service.get_wired_clients("dev-1", lookback_hours=24)


class NormalisationTests(unittest.IsolatedAsyncioTestCase):
    async def test_fields_are_read_from_the_published_paths_and_whitelisted(self) -> None:
        service, _ = _service([_row(ipv6Addresses=["2001:db8::1", "not-an-ip", "2001:DB8::1"])])
        (client,) = await service.get_wired_clients("dev-1", lookback_hours=24)
        self.assertEqual(client.mac_address, "AA:BB:CC:DD:EE:01")
        self.assertEqual(client.ip_addresses, ("10.0.0.5", "2001:db8::1"))
        self.assertEqual((client.vlan, client.port), ("10", "GigabitEthernet1/0/3"))
        self.assertEqual(
            (client.connected_device_id, client.connected_device_name), ("dev-1", "sw1")
        )
        self.assertNotIn("alice", str(client.model_dump()))

    async def test_non_host_addresses_are_dropped_private_ones_kept(self) -> None:
        service, _ = _service(
            [
                _row(
                    ipv4Address="192.168.1.9",
                    ipv6Addresses=["fe80::1", "::", "::1", "ff02::1", "2001:db8::2"],
                ),
                _row("aa:bb:cc:dd:ee:02", ipv4Address="0.0.0.0"),
            ]
        )
        first, second = await service.get_wired_clients("dev-1", lookback_hours=24)
        self.assertEqual(first.ip_addresses, ("192.168.1.9", "2001:db8::2"))
        self.assertEqual(second.ip_addresses, ())

    async def test_missing_values_are_none(self) -> None:
        service, _ = _service([{"id": "aa:bb:cc:dd:ee:02"}, "junk"])
        (client,) = await service.get_wired_clients("dev-1", lookback_hours=24)
        self.assertEqual(client.mac_address, "aa:bb:cc:dd:ee:02")
        self.assertEqual(client.ip_addresses, ())
        self.assertIsNone(client.vlan)
        self.assertIsNone(client.port)
        self.assertIsNone(client.connected_device_id)


def _live_row(mac: str = "aa:bb:cc:dd:ee:01", **extra: object) -> dict[str, object]:
    return _row(mac, type="Wired", hostname="pc1.example.net", **extra)


def _wifi_row(mac: str = "aa:bb:cc:dd:ee:02") -> dict[str, object]:
    return {
        "id": mac,
        "macAddress": mac,
        "type": "Wireless",
        "hostname": "phone7",
        "ipv4Address": "10.0.9.7",
        "connection": {"vlanId": "90", "ssid": "corp"},
        "connectedNetworkDevice": {
            "connectedNetworkDeviceId": "ap-1",
            "connectedNetworkDeviceName": "ap1",
        },
        "location": {"siteHierarchy": "Global/EU/Berlin/B1"},
        "username": "bob",
    }


class LiveLookupRequestTests(unittest.IsolatedAsyncioTestCase):
    async def test_filters_on_the_key_in_both_views_over_the_live_window(self) -> None:
        for key, value, filter_key, filter_value in (
            ("mac_address", "AABB.CCDD.EE01", "macAddress", "aa:bb:cc:dd:ee:01"),
            ("ip_address", "10.0.0.5", "ipv4Address", "10.0.0.5"),
        ):
            with self.subTest(key=key):
                service, client = _service([_live_row()])
                await service.find_clients(key, value)
                body = client.request.call_args.kwargs["json"]
                self.assertEqual(body["views"], ["Wired", "Wireless"])
                self.assertEqual(body["endTime"], 1_000_000_000)
                self.assertEqual(body["startTime"], 1_000_000_000 - 30 * 60_000)
                self.assertEqual(
                    body["filters"],
                    [
                        {"key": filter_key, "operator": "eq", "value": filter_value},
                        {"key": "connectionStatus", "operator": "eq", "value": "connected"},
                    ],
                )
                self.assertEqual(body["page"], {"limit": PAGE_LIMIT, "offset": 1})

    async def test_bad_input_is_refused_before_any_request(self) -> None:
        service, client = _service()
        for key, value in (
            ("mac_address", "not-a-mac"),
            ("ip_address", "10.0.0.256"),
            ("ip_address", "fe80::1"),
            ("hostname", "two words"),
            ("hostname", ""),
            ("serial", "x"),
        ):
            with self.subTest(key=key, value=value):
                with self.assertRaises(CatalystCenterValidationError):
                    await service.find_clients(key, value)
        client.request.assert_not_called()


class LiveLookupResultTests(unittest.IsolatedAsyncioTestCase):
    async def test_wired_and_wireless_rows_are_normalised_without_the_user(self) -> None:
        service, _ = _service([_wifi_row()])
        result = await service.find_clients("mac_address", "aa:bb:cc:dd:ee:02")
        (client,) = result.clients
        self.assertEqual(client.client_type, "Wireless")
        self.assertEqual(client.ssid, "corp")
        self.assertEqual(client.hostname, "phone7")
        self.assertEqual(client.site, "Global/EU/Berlin/B1")
        self.assertEqual(client.connected_device_name, "ap1")
        self.assertEqual(client.ip_addresses, ("10.0.9.7",))
        self.assertNotIn("bob", client.model_dump_json())
        self.assertFalse(result.scanned)

    async def test_rows_the_controller_did_not_filter_are_dropped_here(self) -> None:
        # A controller that ignores an unknown filter key answers with unrelated clients.
        service, _ = _service([_live_row("aa:bb:cc:dd:ee:09"), _live_row("aa:bb:cc:dd:ee:01")])
        result = await service.find_clients("mac_address", "aa:bb:cc:dd:ee:01")
        self.assertEqual([c.mac_address for c in result.clients], ["aa:bb:cc:dd:ee:01"])

    async def test_hostname_matches_the_whole_name_or_its_first_label(self) -> None:
        for wanted, expected in (("pc1", 1), ("PC1.example.net", 1), ("pc", 0), ("pc10", 0)):
            with self.subTest(wanted=wanted):
                service, _ = _service([_live_row()])
                result = await service.find_clients("hostname", wanted)
                self.assertEqual(len(result.clients), expected)

    async def test_no_client_is_an_empty_lookup(self) -> None:
        service, _ = _service([])
        result = await service.find_clients("ip_address", "10.0.0.5")
        self.assertEqual((result.clients, result.scanned, result.complete), ((), False, True))


class LiveLookupScanTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def _service_rejecting_the_filter(*pages: object):
        client = MagicMock()
        client.request = AsyncMock(
            side_effect=[
                CatalystCenterValidationError("rejected", http_status=400),
                *[{"response": page} for page in pages],
            ]
        )
        return CatalystCenterClientDataService(client, MagicMock()), client

    async def test_a_rejected_filter_falls_back_to_a_scan_after_the_hook(self) -> None:
        service, client = self._service_rejecting_the_filter([_live_row(), _wifi_row()])
        order: list[str] = []

        async def before_scan() -> None:
            order.append(f"hook after {client.request.call_count} request(s)")

        result = await service.find_clients("ip_address", "10.0.9.7", before_scan=before_scan)
        self.assertEqual(order, ["hook after 1 request(s)"])
        self.assertEqual([c.hostname for c in result.clients], ["phone7"])
        self.assertTrue(result.scanned and result.complete)
        scan_filters = client.request.call_args.kwargs["json"]["filters"]
        self.assertEqual(
            scan_filters, [{"key": "connectionStatus", "operator": "eq", "value": "connected"}]
        )

    async def test_a_refusing_hook_stops_before_the_scan(self) -> None:
        service, client = self._service_rejecting_the_filter()

        async def refuse() -> None:
            raise RuntimeError("budget")

        with self.assertRaises(RuntimeError):
            await service.find_clients("ip_address", "10.0.9.7", before_scan=refuse)
        self.assertEqual(client.request.call_count, 1)

    async def test_the_scan_stops_at_its_cap_and_says_it_is_incomplete(self) -> None:
        full = [_live_row(f"aa:bb:cc:dd:{i // 256:02x}:{i % 256:02x}") for i in range(PAGE_LIMIT)]
        client = MagicMock()
        client.request = AsyncMock(
            side_effect=[CatalystCenterValidationError("rejected", http_status=400)]
            + [{"response": full}] * 10
        )
        service = CatalystCenterClientDataService(client, MagicMock())
        result = await service.find_clients("ip_address", "10.9.9.9")
        self.assertEqual((result.clients, result.scanned, result.complete), ((), True, False))
        self.assertEqual(client.request.call_count, 1 + 10)

    async def test_other_errors_are_not_turned_into_a_scan(self) -> None:
        client = MagicMock()
        client.request = AsyncMock(side_effect=CatalystCenterAPIError("down"))
        service = CatalystCenterClientDataService(client, MagicMock())
        with self.assertRaises(CatalystCenterAPIError):
            await service.find_clients("ip_address", "10.0.0.5")
        self.assertEqual(client.request.call_count, 1)


def _controller_honouring_filters(clients: list[dict[str, object]]) -> MagicMock:
    """A controller that applies ``eq`` filters on the keys it knows, like the real API."""

    async def request(_credentials, _method, _path, *, json):  # noqa: ANN001
        rows = clients
        for f in json["filters"]:
            key = {"macAddress": "macAddress", "ipv4Address": "ipv4Address", "hostname": "hostname"}
            if f["key"] in key:
                rows = [r for r in rows if r.get(key[f["key"]]) == f["value"]]
        start = json["page"]["offset"] - 1
        return {"response": rows[start : start + PAGE_LIMIT]}

    client = MagicMock()
    client.request = AsyncMock(side_effect=request)
    return client


class LiveHostnameTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_short_name_finds_the_fqdn_although_the_controller_filters_by_equality(
        self,
    ) -> None:
        client = _controller_honouring_filters([_live_row(), _live_row("aa:bb:cc:dd:ee:09")])
        service = CatalystCenterClientDataService(client, MagicMock())
        order: list[str] = []

        async def before_scan() -> None:
            order.append("scan")

        result = await service.find_clients("hostname", "PC1", before_scan=before_scan)

        # An equality filter cannot say "pc1.*": the window is read and matched here, charged.
        self.assertEqual(order, ["scan"])
        self.assertTrue(result.scanned)
        self.assertEqual({c.hostname for c in result.clients}, {"pc1.example.net"})
        for call in client.request.call_args_list:
            self.assertNotIn("hostname", [f["key"] for f in call.kwargs["json"]["filters"]])

    async def test_a_name_with_a_dot_matches_only_that_whole_name(self) -> None:
        longer = _live_row("aa:bb:cc:dd:ee:07")
        longer["hostname"] = "payroll.hr.executive.corp"
        exact = _live_row("aa:bb:cc:dd:ee:08")
        exact["hostname"] = "payroll.hr"
        other = _live_row("aa:bb:cc:dd:ee:06")
        other["hostname"] = "pc1.example.net.other"
        for wanted, expected in (
            ("payroll.hr", {"payroll.hr"}),
            ("pc1.example.net", {"pc1.example.net"}),
            ("PAYROLL.HR.", {"payroll.hr"}),
        ):
            with self.subTest(wanted=wanted):
                service, _ = _service([longer, exact, other, _live_row()])
                result = await service.find_clients("hostname", wanted)
                self.assertEqual({c.hostname for c in result.clients}, expected)


class LiveFilteredPagingTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_full_filtered_page_is_followed_not_reported_as_the_answer(self) -> None:
        unrelated = [_live_row(f"aa:bb:cc:{i // 256:02x}:{i % 256:02x}:00") for i in range(500)]
        wanted = _live_row("aa:bb:cc:dd:ee:77")
        service, client = _service(unrelated, [wanted])
        # A controller that ignored the key filter answers 200 with unrelated clients.
        result = await service.find_clients("mac_address", "aa:bb:cc:dd:ee:77")

        self.assertEqual([c.mac_address for c in result.clients], ["aa:bb:cc:dd:ee:77"])
        self.assertTrue(result.complete and not result.scanned)
        offsets = [c.kwargs["json"]["page"]["offset"] for c in client.request.call_args_list]
        self.assertEqual(offsets, [1, PAGE_LIMIT + 1])

    async def test_pages_that_never_end_are_incomplete_not_a_miss(self) -> None:
        full = [_live_row(f"aa:bb:cc:{i // 256:02x}:{i % 256:02x}:00") for i in range(PAGE_LIMIT)]
        client = MagicMock()
        client.request = AsyncMock(return_value={"response": full})
        service = CatalystCenterClientDataService(client, MagicMock())

        result = await service.find_clients("ip_address", "10.9.9.9")

        self.assertEqual((result.clients, result.scanned, result.complete), ((), False, False))
        self.assertEqual(client.request.call_count, 10)

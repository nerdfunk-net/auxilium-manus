"""DashboardService device-data card: generic aggregates over device_data_records."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from core.models.device_data_records import DeviceDataRecord
from services.dashboard import device_data_card
from services.dashboard.dashboard_service import DashboardService
from services.workflow_context.attribute_path import resolve_path_in

NOW = datetime(2030, 3, 15, 10, 30, tzinfo=UTC)
KEY = "checkmk"
PATH = "checkmk.agent.status"


def _session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    DeviceDataRecord.metadata.create_all(engine, tables=[DeviceDataRecord.__table__])
    return sessionmaker(bind=engine)()


class DeviceDataCardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = _session()
        self.service = DashboardService(self.db)

    def _store(self, name: str, data, key: str = KEY, age: timedelta = timedelta(0)) -> None:
        self.db.add(
            DeviceDataRecord(device_name=name, storage_key=key, data=data, updated_at=NOW - age)
        )
        self.db.commit()

    def _status(self, name: str, status, key: str = KEY) -> None:
        self._store(name, {"checkmk": {"agent": {"status": status}}}, key=key)

    def _run(self, mode: str, path: str = PATH, **kwargs):
        return self.service.device_data(
            storage_key=kwargs.pop("storage_key", KEY), mode=mode, attribute_path=path, **kwargs
        )

    # --- keys and paths -------------------------------------------------

    def test_keys_list_every_storage_key_with_its_record_count(self) -> None:
        self._status("a", "ok")
        self._status("b", "ok")
        self._status("c", "ok", key="other")
        result = self.service.device_data_keys()
        self.assertEqual(
            {(k.storage_key, k.records) for k in result.keys}, {(KEY, 2), ("other", 1)}
        )

    def test_paths_are_the_leaf_paths_of_the_sampled_records(self) -> None:
        self._store("a", {"checkmk": {"agent": {"status": "ok"}, "site": "s1"}, "tags": ["x"]})
        result = self.service.device_data_paths(KEY)
        self.assertEqual(result.paths, ["checkmk.agent.status", "checkmk.site", "tags[0]"])

    def test_paths_of_a_scalar_record_is_the_empty_path(self) -> None:
        self._store("a", "ok")
        self.assertEqual(self.service.device_data_paths(KEY).paths, [""])

    # --- count by value -------------------------------------------------

    def test_count_by_value_groups_devices_by_the_attribute_value(self) -> None:
        for name, status in [("a", "ok"), ("b", "ok"), ("c", "crit"), ("d", "ok")]:
            self._status(name, status)
        result = self._run("count_by_value")
        self.assertEqual([(g.value, g.count) for g in result.groups], [("ok", 3), ("crit", 1)])
        self.assertEqual(result.total_records, 4)
        self.assertIsNone(result.matched)
        self.assertEqual(result.skipped, 0)

    def test_count_by_value_with_match_value_gives_the_number_of_equal_devices(self) -> None:
        for name, status in [("a", "ok"), ("b", "ok"), ("c", "crit")]:
            self._status(name, status)
        result = self._run("count_by_value", match_value="ok")
        self.assertEqual(result.matched, 2)
        self.assertEqual(result.number, 2)

    def test_match_value_still_reports_folded_groups(self) -> None:
        for i in range(device_data_card.MAX_GROUPS + 3):
            self._status(f"d{i}", f"v{i}")
        result = self._run("count_by_value", match_value="v0")
        self.assertEqual(result.matched, 1)
        self.assertTrue(result.truncated)

    def test_missing_attribute_is_skipped_not_grouped(self) -> None:
        self._status("a", "ok")
        self._store("b", {"other": 1})
        result = self._run("count_by_value")
        self.assertEqual(result.skipped, 1)
        self.assertEqual([g.value for g in result.groups], ["ok"])

    def test_booleans_and_numbers_are_grouped_as_text(self) -> None:
        self._status("a", True)
        self._status("b", 3)
        result = self._run("count_by_value")
        self.assertEqual({g.value for g in result.groups}, {"true", "3"})

    def test_scalar_records_are_grouped_by_the_empty_path(self) -> None:
        self._store("a", "ok")
        self._store("b", "ok")
        self._store("c", "bad")
        result = self._run("count_by_value", path="")
        self.assertEqual([(g.value, g.count) for g in result.groups], [("ok", 2), ("bad", 1)])

    def test_more_than_the_group_cap_folds_into_other(self) -> None:
        for i in range(device_data_card.MAX_GROUPS + 3):
            self._status(f"d{i}", f"v{i}")
        result = self._run("count_by_value")
        self.assertEqual(len(result.groups), device_data_card.MAX_GROUPS + 1)
        self.assertTrue(result.groups[-1].other)
        self.assertEqual(result.groups[-1].count, 3)
        self.assertFalse(any(group.other for group in result.groups[:-1]))
        self.assertTrue(result.truncated)

    # --- count records --------------------------------------------------

    def test_count_records_counts_devices_with_the_key(self) -> None:
        self._status("a", "ok")
        self._status("b", "crit")
        self._status("c", "ok", key="other")
        result = self._run("count_records")
        self.assertEqual(result.number, 2)
        self.assertEqual(result.total_records, 2)

    def test_count_records_is_exact_over_the_record_cap(self) -> None:
        for i in range(5):
            self._status(f"d{i}", "ok")
        result = self.service.device_data(storage_key=KEY, mode="count_records", record_limit=3)
        self.assertEqual(result.number, 5)
        self.assertFalse(result.truncated)

    def test_unknown_key_is_an_empty_result(self) -> None:
        result = self._run("count_by_value", storage_key="nope")
        self.assertEqual(result.total_records, 0)
        self.assertEqual(result.groups, [])

    # --- numeric --------------------------------------------------------

    def test_numeric_modes(self) -> None:
        for name, value in [("a", 1), ("b", 2.5), ("c", "4"), ("d", "n/a"), ("e", True)]:
            self._status(name, value)
        self._store("f", {"other": 1})
        expected = {"sum": 7.5, "avg": 2.5, "min": 1, "max": 4}
        for mode, number in expected.items():
            result = self._run(mode)
            self.assertEqual(result.number, number, mode)
            self.assertEqual(result.matched, 3, mode)
            self.assertEqual(result.skipped, 3, mode)  # "n/a", True, missing

    def test_numeric_mode_without_any_number_has_no_result(self) -> None:
        self._status("a", "ok")
        result = self._run("avg")
        self.assertIsNone(result.number)
        self.assertEqual(result.matched, 0)

    # --- value ----------------------------------------------------------

    def test_value_of_a_named_device(self) -> None:
        self._status("a", "ok")
        self._status("b", "crit")
        result = self._run("value", device_name="b")
        self.assertEqual((result.value, result.device_name), ("crit", "b"))

    def test_value_without_device_is_the_latest_record(self) -> None:
        self._store("old", {"checkmk": {"agent": {"status": "ok"}}}, age=timedelta(days=2))
        self._store("new", {"checkmk": {"agent": {"status": "crit"}}}, age=timedelta(hours=1))
        result = self._run("value")
        self.assertEqual((result.value, result.device_name), ("crit", "new"))
        self.assertIsNotNone(result.updated_at)

    def test_value_of_unknown_device_is_none(self) -> None:
        self._status("a", "ok")
        result = self._run("value", device_name="zzz")
        self.assertIsNone(result.value)

    # --- cap ------------------------------------------------------------

    def test_record_cap_marks_the_result_truncated(self) -> None:
        for i in range(5):
            self._status(f"d{i}", "ok")
        result = self.service.device_data(
            storage_key=KEY, mode="count_by_value", attribute_path=PATH, record_limit=3
        )
        self.assertTrue(result.truncated)
        self.assertEqual(result.total_records, 5)
        self.assertEqual(result.groups[0].count, 3)

    def test_record_cap_is_not_reported_when_it_is_exactly_reached(self) -> None:
        for i in range(3):
            self._status(f"d{i}", "ok")
        result = self.service.device_data(
            storage_key=KEY, mode="count_by_value", attribute_path=PATH, record_limit=3
        )
        self.assertFalse(result.truncated)

    # --- review findings --------------------------------------------------

    def test_non_finite_text_is_skipped_in_numeric_modes(self) -> None:
        for name, value in [
            ("a", "nan"),
            ("b", "inf"),
            ("c", "-Infinity"),
            ("d", "1e999"),
            ("e", 2),
        ]:
            self._status(name, value)
        for mode in ("sum", "avg", "min", "max"):
            result = self._run(mode)
            self.assertEqual(result.number, 2, mode)
            self.assertEqual(result.skipped, 4, mode)
        self.assertIsNotNone(self._run("sum").model_dump_json())

    def test_a_dict_or_list_at_the_path_is_skipped_not_served(self) -> None:
        self._status("a", {"secret": "x"})
        self._status("b", ["x"])
        self._status("c", "ok")
        grouped = self._run("count_by_value")
        self.assertEqual([g.value for g in grouped.groups], ["ok"])
        self.assertEqual(grouped.skipped, 2)
        whole = self._run("count_by_value", path="")
        self.assertEqual(whole.groups, [])
        self.assertEqual(whole.skipped, 3)

    def test_value_of_a_structured_attribute_is_none_but_names_the_device(self) -> None:
        self._status("a", {"x": 1})
        result = self._run("value", device_name="a")
        self.assertIsNone(result.value)
        self.assertEqual(result.device_name, "a")

    def test_long_values_are_cut(self) -> None:
        self._status("a", "x" * 1000)
        value = self._run("count_by_value").groups[0].value
        self.assertEqual(len(value), device_data_card.MAX_TEXT)

    def test_a_stored_value_called_like_the_other_bucket_is_not_the_other_bucket(self) -> None:
        for i in range(device_data_card.MAX_GROUPS + 2):
            self._status(f"d{i}", f"v{i}")
        self._status("z", device_data_card.OTHER_LABEL)
        for _ in range(5):
            self._status(f"w{_}", device_data_card.OTHER_LABEL)
        groups = self._run("count_by_value").groups
        self.assertEqual(sum(1 for g in groups if g.other), 1)
        self.assertTrue(
            any(g.value == device_data_card.OTHER_LABEL and not g.other for g in groups)
        )

    def test_a_device_older_than_the_cap_is_still_found(self) -> None:
        self._store("old", {"checkmk": {"agent": {"status": "ok"}}}, age=timedelta(days=30))
        for i in range(4):
            self._status(f"new{i}", "crit")
        result = self._run("value", device_name="old")
        self.assertEqual((result.value, result.device_name), ("ok", "old"))

    def test_count_records_and_value_never_stream_the_documents(self) -> None:
        self._status("a", "ok")
        repo = self.service._device_data_repo
        with (
            patch.object(repo, "iter_by_key", side_effect=AssertionError("streamed")),
            patch.object(repo, "list_by_key", side_effect=AssertionError("listed")),
        ):
            self.assertEqual(self._run("count_records").number, 1)
            self.assertEqual(self._run("value", device_name="a").value, "ok")
        with patch.object(repo, "iter_by_key", side_effect=AssertionError("streamed")):
            self.assertEqual(self._run("value").value, "ok")

    def test_keys_are_capped(self) -> None:
        for i in range(device_data_card.MAX_KEYS + 2):
            self._status("a", "ok", key=f"k{i:04d}")
        self.assertEqual(len(self.service.device_data_keys().keys), device_data_card.MAX_KEYS)

    def test_suggested_paths_round_trip_through_the_resolver(self) -> None:
        data = {
            "interfaces": [{"name": "e0", "status": "up"}, {"name": "e1"}],
            "a.b": {"c": 1},
            "weird[0]": 2,
            "vlans": [10, 20],
            "ok": {"deep": True},
        }
        paths = device_data_card.leaf_paths([data])
        self.assertEqual(
            paths, ["interfaces[0].name", "interfaces[0].status", "ok.deep", "vlans[0]"]
        )
        for path in paths:
            self.assertIsNotNone(resolve_path_in(data, path), path)

    def test_a_root_list_has_no_paths_and_a_root_scalar_the_empty_path(self) -> None:
        self.assertEqual(device_data_card.leaf_paths([[{"a": 1}]]), [])
        self.assertEqual(device_data_card.leaf_paths(["x"]), [""])


if __name__ == "__main__":
    unittest.main()

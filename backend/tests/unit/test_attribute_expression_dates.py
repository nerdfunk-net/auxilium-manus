"""Date functions of the attribute expression language: toDate(), now(), date()."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime
from unittest.mock import patch

from models.workflow_context import Capability, DeviceContext, DeviceStatus
from services.workflow_context.attribute_expression.evaluator import RegexLookup, evaluate
from services.workflow_context.attribute_expression.parser import parse_expression

_NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


def _device(**custom: object) -> DeviceContext:
    return DeviceContext(
        id="d1",
        name="LAB-sw1",
        hostname="lab-sw1",
        network_driver="cisco_ios",
        attribute_bags={"custom": custom},
        capabilities={Capability.IDENTITY},
        status=DeviceStatus.OK,
    )


def _check(text: str, **custom: object) -> bool:
    with patch("services.workflow_context.attribute_date.utc_now", return_value=_NOW):
        return evaluate(
            parse_expression(text),
            _device(**custom),
            default_path="device.name",
            regex=RegexLookup(),
        )


class ToDateTests(unittest.TestCase):
    def test_older_than_ten_days(self) -> None:
        expr = "{custom.sync:toDate():lt({:now('-10d')})}"
        self.assertTrue(_check(expr, sync="2026-12-08"))
        self.assertFalse(_check(expr, sync="2026-12-15"))

    def test_boundary_ge_vs_gt(self) -> None:
        # now('-10d') is 2026-12-11 12:00; a date-only value is midnight, so use datetimes
        self.assertTrue(_check("{custom.s:toDate():ge({:now('-10d')})}", s="2026-12-11T12:00:00"))
        self.assertFalse(_check("{custom.s:toDate():gt({:now('-10d')})}", s="2026-12-11T12:00:00"))

    def test_fixed_date(self) -> None:
        expr = "{custom.s:toDate():ge({:date('2026-12-01')})}"
        self.assertTrue(_check(expr, s="2026-12-08"))
        self.assertFalse(_check(expr, s="2026-11-30"))

    def test_offset_in_value_is_respected(self) -> None:
        expr = "{custom.s:toDate():lt({:date('2026-12-01T00:00:00+00:00')})}"
        self.assertTrue(_check(expr, s="2026-12-01T00:30:00+02:00"))

    def test_custom_format(self) -> None:
        self.assertTrue(_check("{custom.s:toDate('%d.%m.%Y'):lt({:now('-10d')})}", s="08.12.2026"))

    def test_chained_offsets(self) -> None:
        # now - 1y + 2w = 2026-01-04 12:00
        expr = "{custom.s:toDate():gt({:now('-1y + 2w')})}"
        self.assertTrue(_check(expr, s="2026-02-01"))
        self.assertFalse(_check(expr, s="2026-01-01"))

    def test_unparseable_and_missing_are_false(self) -> None:
        expr = "{custom.s:toDate():lt({:now()})}"
        for value in ("garbage", "", None, "2026"):
            self.assertFalse(_check(expr, s=value))
        self.assertFalse(_check("{custom.missing:toDate():lt({:now()})}"))

    def test_naive_is_utc(self) -> None:
        self.assertTrue(
            _check("{custom.s:toDate():equals({:date('2026-12-08T00:00:00Z')})}", s="2026-12-08")
        )


class ParseErrorTests(unittest.TestCase):
    def test_bad_offset_unit(self) -> None:
        with self.assertRaisesRegex(ValueError, "now"):
            parse_expression("{custom.s:toDate():lt({:now('-5x')})}")

    def test_bad_fixed_date(self) -> None:
        with self.assertRaisesRegex(ValueError, "date"):
            parse_expression("{custom.s:toDate():lt({:date('nope')})}")

    def test_now_and_date_must_be_first(self) -> None:
        for text in ("{custom.s:trim():now()}", "{custom.s:trim():date('2026-12-01')}"):
            with self.assertRaisesRegex(ValueError, "first function"):
                parse_expression(text)

    def test_date_requires_argument(self) -> None:
        with self.assertRaises(ValueError):
            parse_expression("{custom.s:toDate():lt({:date()})}")


class ReviewRegressionTests(unittest.TestCase):
    """Findings of doc/analysis/REVIEW.md."""

    def test_quoted_text_against_a_date_is_a_save_time_error(self) -> None:  # 1
        for text in (
            "{custom.s:toDate():lt('2026-12-01')}",
            "{custom.s:toDate():equals('2026-12-08')}",
            "{custom.s:toDate():in('2026-12-08', '2026-12-09')}",
            "{custom.s:toDate():plus('1d'):gt({:now()})}",
        ):
            with self.assertRaisesRegex(ValueError, r"date\(|now\(|today\("):
                parse_expression(text)

    def test_numeric_arguments_of_a_date_still_work(self) -> None:  # 1
        self.assertTrue(
            _check("{custom.s:toDate():plus(86400):gt({:date('2026-12-08')})}", s="2026-12-08")
        )
        self.assertTrue(_check("{custom.s:toDate():gt('5')}", s="2026-12-08"))

    def test_explicit_format_is_strict(self) -> None:  # 2
        expr = "{custom.s:toDate('%d.%m.%Y'):lt({:now()})}"
        self.assertTrue(_check(expr, s="08.12.2026"))
        for value in ("2026-12-08", "08/12/2026"):
            self.assertFalse(_check(expr, s=value))

    def test_format_needs_year_month_and_day(self) -> None:  # 2
        for fmt in ("%Y", "%Y-%m", "%m", "%d.%m", "%Q", "plain"):
            with self.assertRaises(ValueError, msg=fmt):
                parse_expression(f"{{custom.s:toDate('{fmt}'):lt({{:now()}})}}")

    def test_second_format_may_match(self) -> None:  # 2
        expr = "{custom.s:toDate('%d.%m.%Y', '%Y%m%d'):lt({:now()})}"
        self.assertTrue(_check(expr, s="08.12.2026"))
        self.assertTrue(_check(expr, s="20261208"))

    def test_too_many_or_too_long_formats_fail_at_save_time(self) -> None:  # 3
        many = ", ".join(["'%Y-%m-%d'"] * 21)
        with self.assertRaises(ValueError):
            parse_expression(f"{{custom.s:toDate({many}):lt({{:now()}})}}")
        with self.assertRaises(ValueError):
            parse_expression("{custom.s:toDate('" + "%Y-%m-%d" + "x" * 200 + "'):lt({:now()})}")

    def test_bad_runtime_format_is_no_value_not_a_failure(self) -> None:  # 3
        expr = "{custom.s:toDate({custom.fmt}):lt({:now()})}"
        for fmt in ("%Y-%m-%d" + "x" * 300, "%Q", "%Y", "", None):
            self.assertFalse(_check(expr, s="2026-12-08", fmt=fmt))
        self.assertTrue(_check(expr, s="2026-12-08", fmt="%Y-%m-%d"))

    def test_compact_date_is_year_first(self) -> None:  # 4
        expr = "{custom.s:toDate():equals({:date('2026-12-08')})}"
        self.assertTrue(_check(expr, s="20261208"))
        self.assertTrue(_check(expr, s=20261208))

    def test_today_is_midnight_so_the_cutoff_day_is_not_older(self) -> None:  # 5
        older = "{custom.s:toDate():lt({:today('-10d')})}"
        self.assertFalse(_check(older, s="2026-12-11"))
        self.assertTrue(_check(older, s="2026-12-10"))
        self.assertTrue(_check("{custom.s:toDate():ge({:today('-10d')})}", s="2026-12-11"))

    def test_bad_offset_message_names_the_quoted_form(self) -> None:  # 6
        with self.assertRaises(ValueError) as caught:
            parse_expression("{:now('10d'):gt(1)}")
        self.assertIn("'-10d'", str(caught.exception))
        self.assertNotIn("now() + 30d", str(caught.exception))

    def test_ambiguous_dates_are_day_first(self) -> None:  # 7
        self.assertTrue(_check("{custom.s:toDate():equals({:date('2026-12-08')})}", s="08/12/2026"))
        self.assertTrue(_check("{custom.s:toDate():equals({:date('2026-08-12')})}", s="12/08/2026"))

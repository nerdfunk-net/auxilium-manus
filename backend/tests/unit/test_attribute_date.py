"""Tests for the timestamp conversion helpers of update-attribute."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime
from unittest.mock import patch

from services.workflow_context.attribute_date import (
    MAX_TIMESTAMP_LENGTH,
    convert_now,
    convert_timestamp,
    is_now_expression,
    parse_timestamp,
    probe_timestamp_transform,
    validate_input_formats,
    validate_output_format,
)


class ConvertTimestampTests(unittest.TestCase):
    def test_varied_source_formats_give_the_same_date(self) -> None:
        for text in [
            "2026-Dec-21",
            "21 December 2026",
            "2026/12/21 15:39",
            "21-Dec-2026",
            "2026-12-21",
            "21.12.2026",
            "  21-Dec-2026  ",
        ]:
            with self.subTest(text=text):
                self.assertEqual(
                    convert_timestamp(text, output_format="%d.%m.%Y"),
                    "21.12.2026",
                )

    def test_nautobot_date_is_the_iso_format(self) -> None:
        self.assertEqual(convert_timestamp("21-Dec-2026", output_format="%Y-%m-%d"), "2026-12-21")

    def test_datetime_output_keeps_the_time_and_stays_naive(self) -> None:
        self.assertEqual(
            convert_timestamp("2026/12/21 15:39", output_format="%Y-%m-%dT%H:%M:%S"),
            "2026-12-21T15:39:00",
        )

    def test_day_first_is_the_default_for_ambiguous_dates(self) -> None:
        self.assertEqual(convert_timestamp("03/04/2026", output_format="%Y-%m-%d"), "2026-04-03")

    def test_month_first_can_be_chosen(self) -> None:
        self.assertEqual(
            convert_timestamp("03/04/2026", output_format="%Y-%m-%d", dayfirst=False),
            "2026-03-04",
        )

    def test_year_first_reads_two_digit_leading_numbers_as_year(self) -> None:
        self.assertEqual(
            convert_timestamp("26-12-21", output_format="%Y-%m-%d", yearfirst=True),
            "2026-12-21",
        )

    def test_explicit_input_format_wins_over_guessing(self) -> None:
        # dateutil would read 03/04/2026 day first; the explicit format says month first.
        self.assertEqual(
            convert_timestamp("03/04/2026", output_format="%Y-%m-%d", input_formats=["%m/%d/%Y"]),
            "2026-03-04",
        )

    def test_input_formats_fall_back_to_guessing(self) -> None:
        self.assertEqual(
            convert_timestamp("21-Dec-2026", output_format="%Y-%m-%d", input_formats=["%m/%d/%Y"]),
            "2026-12-21",
        )

    def test_unparseable_values_return_none(self) -> None:
        for text in ["", "   ", "not a date", "2026-13-45", "N/A"]:
            with self.subTest(text=text):
                self.assertIsNone(convert_timestamp(text, output_format="%Y-%m-%d"))

    def test_fuzzy_text_is_not_parsed(self) -> None:
        self.assertIsNone(convert_timestamp("renewal due on 21-Dec-2026", output_format="%Y-%m-%d"))

    def test_incomplete_values_are_not_filled_from_today(self) -> None:
        # dateutil fills a missing year, month or day from today; that would be a silent wrong date.
        for text in ["1", "21", "2026", "December", "Dec", "Jan", "15:39", "00:00", "21 Dec"]:
            with self.subTest(text=text):
                self.assertIsNone(convert_timestamp(text, output_format="%Y-%m-%d"))

    def test_incomplete_values_stay_unparsed_with_input_formats_set(self) -> None:
        self.assertIsNone(
            convert_timestamp("2026", output_format="%Y-%m-%d", input_formats=["%d/%m/%Y"])
        )

    def test_a_complete_date_without_a_time_still_parses(self) -> None:
        for text in ["2026-12-31", "Dec 31 2026", "31/12/26", "2024-02-29"]:
            with self.subTest(text=text):
                self.assertIsNotNone(convert_timestamp(text, output_format="%Y-%m-%d"))

    def test_overlong_input_returns_none(self) -> None:
        self.assertIsNone(
            convert_timestamp("1" * (MAX_TIMESTAMP_LENGTH + 1), output_format="%Y-%m-%d")
        )


class ValidateInputFormatsTests(unittest.TestCase):
    def test_rejects_too_many_and_too_long_formats(self) -> None:
        with self.assertRaisesRegex(ValueError, "at most"):
            validate_input_formats(["%d/%m/%Y"] * 21)
        with self.assertRaisesRegex(ValueError, "longer than"):
            validate_input_formats(["%d" * 101])


class ParseTimestampTests(unittest.TestCase):
    def test_returns_a_datetime(self) -> None:
        parsed = parse_timestamp("21 December 2026 08:15")
        assert parsed is not None
        self.assertEqual((parsed.year, parsed.month, parsed.day), (2026, 12, 21))
        self.assertEqual((parsed.hour, parsed.minute), (8, 15))

    def test_a_bad_input_format_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "input format"):
            parse_timestamp("21-Dec-2026", input_formats=["plain text"])


class ValidateOutputFormatTests(unittest.TestCase):
    def test_accepts_strftime_codes(self) -> None:
        self.assertEqual(validate_output_format(" %d.%m.%Y "), "%d.%m.%Y")

    def test_rejects_formats_without_a_real_directive(self) -> None:
        for bad in ["%", "%Q", "done: 100%", "%%", "%n", "%t", "%Y%n%d", "%Y-%m-%d%", "%-d"]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "output_format"):
                validate_output_format(bad)

    def test_accepts_literal_text_around_directives(self) -> None:
        self.assertEqual(validate_output_format("Due %d.%m.%Y (100%%)"), "Due %d.%m.%Y (100%%)")

    def test_rejects_an_overlong_format(self) -> None:
        with self.assertRaisesRegex(ValueError, "output_format"):
            validate_output_format("%Y" * 101)

    def test_rejects_empty_and_code_free_formats(self) -> None:
        for bad in ["", "   ", "date"]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "output_format"):
                validate_output_format(bad)


class ProbeTimestampTests(unittest.TestCase):
    def test_probe_reports_the_converted_value(self) -> None:
        result = probe_timestamp_transform(source_text="21-Dec-2026", output_format="%Y-%m-%d")
        self.assertTrue(result["parsed"])
        self.assertEqual(result["destination_value"], "2026-12-21")
        self.assertEqual(result["source_text"], "21-Dec-2026")

    def test_probe_reports_a_value_that_does_not_parse(self) -> None:
        result = probe_timestamp_transform(source_text="soon", output_format="%Y-%m-%d")
        self.assertFalse(result["parsed"])
        self.assertIsNone(result["destination_value"])


_FIXED_NOW = datetime(2026, 12, 21, 23, 30, 5, tzinfo=UTC)


class NowOffsetTests(unittest.TestCase):
    def _convert(self, expression: str, output_format: str = "%Y-%m-%d", now=_FIXED_NOW) -> str:
        with patch("services.workflow_context.attribute_date.utc_now", return_value=now):
            return convert_now(output_format=output_format, expression=expression)

    def test_days_weeks_hours_minutes_seconds(self) -> None:
        full = "%Y-%m-%dT%H:%M:%S"
        self.assertEqual(self._convert("now() + 30d"), "2027-01-20")
        self.assertEqual(self._convert("now()-1w"), "2026-12-14")
        self.assertEqual(self._convert("now() + 2h", full), "2026-12-22T01:30:05")
        self.assertEqual(self._convert("now() - 90min", full), "2026-12-21T22:00:05")
        self.assertEqual(self._convert("now() + 10s", full), "2026-12-21T23:30:15")

    def test_months_and_years_keep_the_day_and_clamp_at_month_end(self) -> None:
        self.assertEqual(self._convert("now() + 1y"), "2027-12-21")
        self.assertEqual(self._convert("now() + 3mo"), "2027-03-21")
        jan_31 = datetime(2026, 1, 31, 8, 0, tzinfo=UTC)
        self.assertEqual(self._convert("now() + 1mo", now=jan_31), "2026-02-28")
        leap = datetime(2024, 2, 29, 8, 0, tzinfo=UTC)
        self.assertEqual(self._convert("now() + 1y", now=leap), "2025-02-28")

    def test_terms_chain_and_spaces_and_case_are_free(self) -> None:
        self.assertEqual(self._convert("NOW() + 1y - 2d"), "2027-12-19")
        self.assertEqual(self._convert("  now ( )+1Y -  2D "), "2027-12-19")
        self.assertEqual(self._convert("now() + 1d + 1d"), "2026-12-23")

    def test_the_offset_may_cross_midnight(self) -> None:
        self.assertEqual(self._convert("now() + 1h"), "2026-12-22")

    def test_an_offset_beyond_the_range_is_an_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "now"):
            self._convert("now() + 100001d")
        with self.assertRaisesRegex(ValueError, "now"):
            self._convert("now() + 9999y")

    def test_the_probe_evaluates_an_offset_sample(self) -> None:
        with patch("services.workflow_context.attribute_date.utc_now", return_value=_FIXED_NOW):
            result = probe_timestamp_transform(source_text="now() + 30d", output_format="%Y-%m-%d")
        self.assertEqual(result["destination_value"], "2027-01-20")


class NowTests(unittest.TestCase):
    def test_now_expression_is_recognised(self) -> None:
        for text in ["now()", "NOW()", "  Now( )  ", "now ()"]:
            with self.subTest(text=text):
                self.assertTrue(is_now_expression(text))

    def test_other_text_is_not_now(self) -> None:
        for text in ["now", "custom.now()", "", "device.name", "nowhere"]:
            with self.subTest(text=text):
                self.assertFalse(is_now_expression(text))

    def test_a_malformed_now_expression_is_an_error(self) -> None:
        for text in ["now(1)", "now() 30d", "now() +", "now() + 5x", "now() + d", "now(", "now()x"]:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, r"now\(\)"):
                is_now_expression(text)

    def test_convert_now_uses_the_current_utc_time(self) -> None:
        with patch("services.workflow_context.attribute_date.utc_now", return_value=_FIXED_NOW):
            self.assertEqual(convert_now(output_format="%Y-%m-%d"), "2026-12-21")
            self.assertEqual(convert_now(output_format="%Y-%m-%dT%H:%M:%S"), "2026-12-21T23:30:05")
            self.assertEqual(convert_now(output_format="%d.%m.%Y %H:%M"), "21.12.2026 23:30")

    def test_convert_now_validates_the_output_format(self) -> None:
        with self.assertRaisesRegex(ValueError, "output_format"):
            convert_now(output_format="date")

    def test_probe_accepts_now_as_the_sample(self) -> None:
        with patch("services.workflow_context.attribute_date.utc_now", return_value=_FIXED_NOW):
            result = probe_timestamp_transform(source_text="now()", output_format="%Y-%m-%d")
        self.assertTrue(result["parsed"])
        self.assertEqual(result["destination_value"], "2026-12-21")


if __name__ == "__main__":
    unittest.main()

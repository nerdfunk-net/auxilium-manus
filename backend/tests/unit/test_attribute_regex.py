"""Tests for attribute regex helpers."""

from __future__ import annotations

import unittest

from services.workflow_context.attribute_regex import (
    ReplacementTooLargeError,
    apply_regex_content_replace,
    apply_regex_transform,
    probe_regex_transform,
)


class AttributeRegexTests(unittest.TestCase):
    def test_probe_returns_groups_and_destination(self) -> None:
        result = probe_regex_transform(
            source_text="l123-router-1.local.zz",
            pattern=r"^([^-]+)-",
            destination_template=r"DC-\1",
        )
        self.assertTrue(result["matched"])
        self.assertEqual(result["full_match"], "l123-")
        self.assertEqual(result["groups"], {"1": "l123"})
        self.assertEqual(result["destination_value"], "DC-l123")

    def test_apply_returns_none_when_no_match(self) -> None:
        value = apply_regex_transform(
            source_text="switchonly.local.zz",
            pattern=r"^([^-]+)-",
            destination_template=r"DC-\1",
        )
        self.assertIsNone(value)

    def test_case_insensitive_flag(self) -> None:
        result = probe_regex_transform(
            source_text="L123-router-1.local.zz",
            pattern=r"^([^-]+)-",
            destination_template=r"DC-\1",
            flags={"case_insensitive": True},
        )
        self.assertTrue(result["matched"])
        self.assertEqual(result["destination_value"], "DC-L123")

    def test_named_group_template(self) -> None:
        result = probe_regex_transform(
            source_text="l123-router-1.local.zz",
            pattern=r"^(?P<site>[^-]+)-router",
            destination_template=r"DC-\g<site>",
        )
        self.assertEqual(result["named_groups"], {"site": "l123"})
        self.assertEqual(result["destination_value"], "DC-l123")

    def test_modifier_upper_and_lower(self) -> None:
        kwargs = {"source_text": "l123-Router-1", "pattern": r"^([^-]+)-([^-]+)-"}
        upper = probe_regex_transform(destination_template=r"DC-{{ \1 | upper }}", **kwargs)
        self.assertEqual(upper["destination_value"], "DC-L123")
        lower = probe_regex_transform(destination_template=r"{{ \g<2> | lower }}", **kwargs)
        self.assertEqual(lower["destination_value"], "router")

    def test_modifier_chain_and_mixed_text_inside_braces(self) -> None:
        result = probe_regex_transform(
            source_text="  ab-cd ",
            pattern=r"^(\s*ab)-(cd\s*)$",
            destination_template=r"x-{{ \1-\2 | strip | upper }}-y",
        )
        self.assertEqual(result["destination_value"], "x-AB-CD-y")

    def test_braces_without_modifier_expand_backrefs(self) -> None:
        result = probe_regex_transform(
            source_text="l1-r", pattern=r"^([^-]+)-", destination_template=r"{{ \1 }}!"
        )
        self.assertEqual(result["destination_value"], "l1!")

    def test_unknown_modifier_raises(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown modifier 'reverse'"):
            probe_regex_transform(
                source_text="l1-r",
                pattern=r"^([^-]+)-",
                destination_template=r"{{ \1 | reverse }}",
            )

    def test_invalid_group_reference_raises_value_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "invalid destination_template"):
            probe_regex_transform(
                source_text="l1-r", pattern=r"^([^-]+)-", destination_template=r"\5"
            )


class LiteralContentReplaceTests(unittest.TestCase):
    def test_literal_keeps_backslashes_and_counts_matches(self) -> None:
        text, count = apply_regex_content_replace(
            source_text="a b a",
            pattern="a",
            replacement=r"\1 \g<x> \n",
            literal=True,
        )
        self.assertEqual((text, count), (r"\1 \g<x> \n b \1 \g<x> \n", 2))

    def test_without_literal_backrefs_are_still_expanded(self) -> None:
        text, _ = apply_regex_content_replace(source_text="ab", pattern="(a)", replacement=r"\1\1")
        self.assertEqual(text, "aab")

    def test_literal_expansion_above_the_cap_is_refused_before_it_is_built(self) -> None:
        with self.assertRaises(ReplacementTooLargeError):
            apply_regex_content_replace(
                source_text="a" * 100,
                pattern=".",
                replacement="b" * 100,
                literal=True,
                max_chars=5000,
            )

    def test_literal_result_at_the_cap_is_allowed(self) -> None:
        text, count = apply_regex_content_replace(
            source_text="aa", pattern="a", replacement="bb", literal=True, max_chars=4
        )
        self.assertEqual((text, count), ("bbbb", 2))

    def test_replace_all_false_counts_one_match_against_the_cap(self) -> None:
        text, count = apply_regex_content_replace(
            source_text="a" * 100,
            pattern="a",
            replacement="b" * 100,
            literal=True,
            replace_all=False,
            max_chars=300,
        )
        self.assertEqual((len(text), count), (199, 1))


if __name__ == "__main__":
    unittest.main()

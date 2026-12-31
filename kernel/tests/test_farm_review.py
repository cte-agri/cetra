# SPDX-License-Identifier: MIT
import unittest
import sys
from itertools import permutations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cetra_kernel.farm import (
    TableError,
    assert_comparisons,
    check,
    compare,
    definition,
    summarize,
)

FRUIT = ("greenhouse_vegetables", "visible_fruit")


def row(d, n, survey, group="A"):
    return dict(
        group=group,
        at=f"2026-12-{d:02}",
        plants=10,
        value=n,
        survey=survey,
        cycle="c1",
        method="visual",
    )


class Review(unittest.TestCase):
    def test_no_tie_break_by_input_order(self):
        for rows in [
            [row(1, 100, "X"), row(8, 120, "Y"), row(8, 130, "Z")],
            [row(1, 100, "X"), row(8, 120, "Y"), row(9, 130, "X")],
        ]:
            for order in permutations(rows):
                (result,) = compare(order + order, *FRUIT)
                self.assertIsNone(result["value"])
                self.assertEqual(result["reasons"][0]["code"], "order_unknown")

    def test_duplicate_surveys_and_singletons_never_disappear(self):
        rows = [row(1, 100, "X"), row(1, 105, "X"), row(2, 105, "Y", "B")]
        for order in permutations(rows):
            a, b = compare(order, *FRUIT)
            self.assertEqual(
                [a["reasons"][0]["code"], b["reasons"][0]["code"]],
                ["several_records", "insufficient_history"],
            )

    def test_later_pair_cannot_change_previous_duration(self):
        def milk(start, end, value):
            return dict(
                group="B",
                start=f"2026-06-{start:02}",
                end=f"2026-06-{end:02}",
                value=value,
                cows=40,
                basis="shipped",
            )

        rows = [milk(1, 8, 840), milk(9, 19, 1170), milk(19, 25, 70)]
        for end, expected in [
            (None, None),
            ("inclusive", "3/88"),
            ("exclusive", "-3/40"),
        ]:
            first = compare(rows[:2], "dairy", period_end=end)[0]
            self.assertEqual(first["exact"], expected)
            self.assertEqual(first, compare(rows, "dairy", period_end=end)[0])
        self.assertEqual(first["basis"]["duration_days"], ["7", "10"])

    def test_conditions_and_summary(self):
        rows = [
            dict(group="private", at="2026-12-07", value=112, plants=10),
            dict(group="private", at="2026-12-14", value=128, plants=12),
        ]
        (result,) = compare(rows, *FRUIT)
        self.assertEqual((result["status"], result["exact"]), ("conditional", "-8/15"))
        self.assertEqual(result["basis"]["rates"], ["56/5", "32/3"])
        self.assertEqual(summarize([result])["reversals"]["conditional"], 1)
        (held,) = compare(rows, *FRUIT, strict=True)
        self.assertEqual(held["status"], "hold")
        self.assertIsNone(held["value"])
        report = summarize([held])
        self.assertEqual(report["blockers"]["condition_missing.survey"], 1)
        self.assertNotIn("private", str(report))

    def test_no_assumed_moisture(self):
        rows = definition("paddy")["example"]
        for r in rows:
            del r["moisture"]
        (held,) = compare(rows, "paddy")
        self.assertEqual(held["status"], "hold")
        self.assertEqual(held["reasons"][0]["field"], "moisture")

    def test_invalid_columns(self):
        with self.assertRaisesRegex(TableError, "plants"):
            compare([dict(row(1, 100, "X"), plants=0.5)], *FRUIT)
        with self.assertRaisesRegex(TableError, "value"):
            compare([row(1, 0.2, "X")], *FRUIT)
        with self.assertRaisesRegex(TableError, "moisture"):
            compare(
                [dict(group="A", at="2025", value=400, area=10, moisture=101)], "paddy"
            )
        with self.assertRaises(TableError):
            compare([row(1, 100, "X")], *FRUIT, columns={"plants": "value"})

    def test_grading_and_coverage(self):
        opts = dict(make=list, columns={k: k for k in definition(*FRUIT)["names"]})

        def wrong_magnitude(rows):
            v = compare(rows, *FRUIT)[0]["value"]
            return None if v is None else v * 1000

        assert_comparisons(wrong_magnitude, *FRUIT, **opts)
        with self.assertRaises(AssertionError):
            assert_comparisons(wrong_magnitude, *FRUIT, grading="value", **opts)
        with self.assertRaises(AssertionError):
            assert_comparisons(
                lambda x: None, *FRUIT, columns={}, make=list, allow_not_visible=True
            )
        for broken in [
            lambda x: float("inf"),
            lambda x: [{"change": 1}, {"change": 2}],
            lambda x: {"other": 4},
        ]:
            self.assertEqual(check(broken, *FRUIT, **opts)[0]["result"], "error")

        def bug(rows):
            raise ValueError()

        self.assertTrue(all(t["result"] == "error" for t in check(bug, *FRUIT, **opts)))
        assert_comparisons(
            lambda rows: compare(rows, *FRUIT)[0]["value"],
            *FRUIT,
            grading="value",
            **opts,
        )

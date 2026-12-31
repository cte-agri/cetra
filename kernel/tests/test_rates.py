# SPDX-License-Identifier: MIT
"""Exact per-entity rates for additive observations over known intervals."""
import json
import sys
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cetra_kernel as ck


class Rates(unittest.TestCase):
    def setUp(self):
        self.rows = json.loads((ROOT / "examples/harvest-periods.json").read_text())

    def rate(self):
        return ck.evaluate(self.rows, "sample_rate_delta")

    def test_total_and_rate_answer_distinct_questions(self):
        answers = {r["question"]: r for r in ck.inspect(self.rows)}
        for q, v in [
            ("baseline_direction", "increased"),
            ("sample_mean_delta", "0.8"),
            ("reported_delta", "32"),
        ]:
            self.assertEqual(answers[q]["value"], v)
            self.assertIn("not_a_daily_rate", answers[q]["limits"])
            self.assertIn("unequal_durations", answers[q]["limits"])
        result = answers["sample_rate_delta"]
        self.assertEqual(result["basis"]["duration_days"], ["7", "10"])
        self.assertEqual(result["basis"]["rates"], ["3/10", "29/100"])
        self.assertEqual((result["value"], result["unit"]), ("-0.01", "kg/plant/day"))
        self.assertNotIn("not_a_daily_rate", result["limits"])
        self.assertEqual(result, ck.evaluate(self.rows[::-1] * 2, "sample_rate_delta"))

    def test_different_denominators_units_and_offsets(self):
        a, b = self.rows
        a.update(
            value="1000",
            unit="g",
            sample=dict(n=5, complete=True),
            time=dict(start="2026-05-31T19:00:00-05:00", end="2026-06-01T12:00:00Z"),
        )
        b.update(
            value=8,
            sample=dict(n=2, complete=True),
            time=dict(start="2026-06-08T00:00:00Z", end="2026-06-08T12:00:00.000001Z"),
        )
        result = self.rate()
        expected = Fraction(4 * 86400000000, 43200000001) - Fraction(2, 5)
        self.assertEqual(Fraction(result["basis"]["exact"]), expected)
        self.assertIn("not_matched_entities", result["limits"])

    def test_incomplete_sample_and_overlapping_intervals(self):
        a, b = self.rows
        b["sample"]["complete"] = False
        self.assertEqual(self.rate()["reason"], "coverage_unverified")
        b["sample"]["complete"] = True
        b["time"]["start"] = a["time"]["start"]
        self.assertEqual(self.rate()["reason"], "order_uncertain")

    def test_stocks_and_days_do_not_authorize_daily_rates(self):
        a, b = self.rows
        for r in self.rows:
            r.update(metric="visible_fruit@1", unit="fruit")
        self.assertEqual(self.rate()["reason"], "period_total_required")
        for r in self.rows:
            r.update(
                metric="harvest_mass@1", unit="kg", time={"at": r["time"]["start"]}
            )
        self.assertEqual(self.rate()["reason"], "interval_required")

    def test_explicit_profile_required(self):
        for r in self.rows:
            r.update(metric="crates@1", unit="crate")
        profile = dict(
            metric="crates@1",
            unit="crate",
            entity="plant",
            requires=["plot"],
            kind="count",
        )
        for flag, want in [
            (True, "sample_daily_rates"),
            (False, "period_total_required"),
            ("true", "invalid_profile"),
        ]:
            ans = ck.evaluate(
                self.rows,
                "sample_rate_delta",
                profiles=[dict(profile, period_total=flag)],
            )
            self.assertEqual(ans["reason"], want)

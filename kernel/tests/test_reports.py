# SPDX-License-Identifier: MIT
import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from itertools import product
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cetra_kernel.farm import TableError
from cetra_kernel.farm.reports import compare_reports, summarize_reports, main

MASS = ROOT / "examples/reported-mass.csv"
MEANS = ROOT / "examples/reported-means.csv"


def row(n, value, **options):
    r = dict(
        id=str(n),
        group="one",
        day=f"2026-03-{n:02}",
        unit="kg",
        value=value,
        scope="single",
        role="independent",
        stage="harvested",
    )
    r.update(options)
    return r


def mean(n, value, **options):
    return dict(
        row(n, value, **options), metric="size", mode="reported_mean", version="1"
    )


def compare(rows, q="mass_delta", **opts):
    return compare_reports(rows, q, **opts)["results"]


class Reports(unittest.TestCase):
    def test_unit_flip_and_interval(self):
        exact, partial, ambiguous = compare(
            MASS, "mass_direction", joint=True, bounds=True
        )
        self.assertEqual((exact["value"], exact["exact_delta"]), ("increased", "250"))
        self.assertEqual(exact["basis"]["unit_conversions"], {"kg": "1", "t": "1000"})
        self.assertEqual(partial["status"], "conditional")
        self.assertEqual(partial["possible_delta"], {"min": "100", "max": None})
        self.assertEqual(partial["value"], "increased")
        self.assertIsNone(partial["exact_delta"])
        self.assertEqual(partial["assumed"], ["missing_lines_add_nonnegative_mass"])
        self.assertEqual(ambiguous["status"], "hold")
        self.assertIsNone(ambiguous["direction"])
        self.assertEqual(ambiguous["possible_delta"], {"min": None, "max": "100"})
        self.assertEqual(
            ambiguous["basis"]["missing_values"], {"before": 1, "after": 0}
        )

    def test_scope_is_explicit(self):
        for f, q in ((MASS, "mass_delta"), (MEANS, "mean_direction")):
            for r in compare(f, q):
                self.assertIn("joint_unallocated", r["reasons"])
                self.assertIsNone(r["value"])
                self.assertEqual(r["possible_delta"], dict(min=None, max=None))
        got = compare([row(1, 10), row(2, 11, scope="joint")], joint=True)[0]
        self.assertEqual(got["reasons"], ["scope_changed"])

    def test_no_bridging_or_zero_fill(self):
        rows = [row(1, 12), row(2, None), row(3, 0), row(4, 0)]
        for q in ["mass_direction", "mass_delta"]:
            a, b, c = compare(rows, q)
            self.assertEqual(
                [a["status"], b["status"], c["status"]], ["hold", "hold", "answered"]
            )
            self.assertIsNone(a["value"])
            self.assertEqual(c["exact_delta"], "0")
        self.assertRaises(TableError, compare, rows, bounds=True)
        self.assertRaises(TableError, compare, rows, joint="yes")

    def test_independent_lines_replay_and_false_dedup(self):
        a, b, c = row(1, 500, unit="g"), row(2, 1), row(1, 500, id="other", unit="g")
        r = compare([a, b, c])
        self.assertEqual(r, compare([b, c, a, a, c]))
        self.assertEqual(r[0]["value"], "0")
        self.assertEqual(r[0]["evidence"]["before"], ["1", "other"])
        self.assertRaises(TableError, compare, [a, b, dict(a, value=9)])
        self.assertRaises(TableError, compare, [a, dict(b, id="1")])
        self.assertEqual(compare([a, dict(b, value=".4")])[0]["status"], "hold")
        self.assertEqual(compare([a, dict(b, value="0.4")])[0]["value"], "-1/10")

    def test_no_mixed_semantics(self):
        for bad, code in [
            (row(2, 3, stage="packed"), "stage_changed"),
            (row(2, 3, role="detail"), "not_independent"),
            (row(2, 3, role="total"), "not_independent"),
            (row(2, 3, role="unreported"), "not_independent"),
            (row(2, None, unit="box"), "unsupported_unit"),
            (row(2, 3, unit="box"), "unsupported_unit"),
            (row(2, -1), "value_invalid"),
        ]:
            r = compare([row(1, 1), bad], "mass_direction", bounds=True)[0]
            self.assertIn(code, r["reasons"])
            self.assertIsNone(r["exact_delta"])
            self.assertEqual(r["status"], "hold")
        r = compare([row(1, 2, stage="unknown"), row(2, 3, stage="unknown")])[0]
        self.assertIn("stage_unknown", r["limits"])

    def test_bounds_against_all_completions(self):
        # Totals already known are 0..3. Four additional units suffice
        # to witness either possible sign whenever a missing side is open.
        for a, b, ma, mb in product(range(4), range(4), range(2), range(2)):
            rows = [row(1, a), row(2, b)]
            if ma:
                rows.append(row(1, None, id="x"))
            if mb:
                rows.append(row(2, None, id="y"))
            possible = {
                (y > x) - (y < x)
                for x in range(a, a + 4 * ma + 1)
                for y in range(b, b + 4 * mb + 1)
            }
            r = compare(rows, "mass_direction", bounds=True)[0]
            expected = (
                {-1: "decreased", 0: "unchanged", 1: "increased"}[next(iter(possible))]
                if len(possible) == 1
                else None
            )
            self.assertEqual(r["value"], expected)
            self.assertEqual(
                r["status"],
                "hold"
                if expected is None
                else "conditional"
                if ma or mb
                else "answered",
            )

    def test_means_never_pooled(self):
        uncertain, clear = compare(MEANS, "mean_direction", joint=True)
        self.assertEqual(uncertain["reasons"], ["direction_uncertain"])
        self.assertEqual(uncertain["possible_delta"], {"min": "-1", "max": "4"})
        self.assertIsNone(uncertain["value"])
        self.assertEqual(clear["value"], "increased")
        self.assertIsNone(clear["exact_delta"])
        self.assertIn("not_pooled_or_matched", clear["limits"])
        self.assertIn("method_unknown", clear["limits"])

    def test_all_mean_pairs(self):
        for a, b, c, d in product(range(-1, 3), repeat=4):
            rows = [mean(1, a), mean(1, b, id="b"), mean(2, c), mean(2, d, id="d")]
            r = compare(rows, "mean_direction")[0]
            deltas = {y - x for x, y in product((a, b), (c, d))}
            signs = {(z > 0) - (z < 0) for z in deltas}
            self.assertEqual(
                r["possible_delta"], {"min": str(min(deltas)), "max": str(max(deltas))}
            )
            self.assertEqual(r["status"] == "answered", len(signs) == 1)
            self.assertEqual(r["exact_delta"] is not None, len(deltas) == 1)

    def test_singletons_and_series(self):
        rows = [
            mean(1, 7),
            mean(2, 7),
            mean(3, 1, group="two"),
            dict(mean(4, 1), metric="other"),
        ]
        out = compare_reports(rows, "mean_direction")
        self.assertEqual(out["single_day_series"], 2)
        self.assertEqual(out["results"][0]["value"], "unchanged")
        summary = summarize_reports(compare_reports(rows[2:], "mean_direction"))
        self.assertEqual(summary["pairs"], 0)
        self.assertIsNone(summary["percent"]["answered"])

    def test_measurement_changes(self):
        for bad in (
            dict(version="2"),
            dict(unit="cm"),
            dict(mode="individual"),
            dict(method="other"),
            dict(position="top"),
            dict(value=None),
            dict(version=""),
        ):
            r = compare([mean(1, 2), dict(mean(2, 3), **bad)], "mean_direction")[0]
            self.assertEqual(r["status"], "hold")
            self.assertIsNone(r["value"])
            self.assertTrue(r["next"])

    def test_overlapping_diagnostics(self):
        rows = [row(1, 2, unit="bucket"), row(2, ""), row(3, 1), row(4, 2)]
        report = compare_reports(rows, "mass_delta")
        info = summarize_reports(report)
        self.assertEqual(
            info["hold_combinations"],
            {"unsupported_unit+value_missing": 1, "value_missing": 1},
        )
        self.assertEqual(info["blockers"], {"unsupported_unit": 1, "value_missing": 2})
        self.assertEqual(info["pairs"], 3)

    def test_plans_and_exclusions(self):
        a = row(1, 4, lifecycle="active", assertion="actual_report")
        b = row(2, 20, lifecycle="active", assertion="planned")
        c = row(3, 2, lifecycle="active", assertion="observation")
        d = row(4, 50, lifecycle="voided", assertion="observation")
        info = compare_reports([a, b, c, d], "mass_delta")
        self.assertEqual(info["excluded_rows"], {"assertion": 1, "lifecycle": 1})
        self.assertEqual([r["value"] for r in info["results"]], ["-2"])
        self.assertEqual(compare([b, d]), [])
        for invalid in (row(2, 3), dict(c, assertion="unknown"), dict(c, lifecycle="")):
            self.assertRaises(TableError, compare, [a, invalid])

    def test_structural_errors(self):
        for bad in (
            dict(day="2026-02-30"),
            dict(day="2026"),
            dict(scope="?"),
            dict(id=""),
            dict(group=" "),
        ):
            self.assertRaises(TableError, compare, [row(1, 1), dict(row(2, 3), **bad)])
        self.assertRaises(TableError, compare, [])
        self.assertRaises(TableError, compare, [row(1, 1)], "mean_direction")

    def test_cli_summary(self):
        for path, expected in ((MASS, 1), (ROOT / "not-a-real-file", 2)):
            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.object(
                sys,
                "argv",
                [
                    "cmd",
                    str(path),
                    "--question",
                    "mass_direction",
                    "--joint",
                    "--bounds",
                    "--summary",
                ],
            ), redirect_stdout(stdout), redirect_stderr(stderr):
                self.assertEqual(main(), expected)
            self.assertNotIn(str(path), stderr.getvalue())
            if expected == 1:
                summary = json.loads(stdout.getvalue())
                self.assertEqual(
                    summary["status"], dict(answered=1, conditional=1, hold=1)
                )
                for private in ["AB", "h2", "2026-", "1100", "evidence"]:
                    self.assertNotIn(private, stdout.getvalue())

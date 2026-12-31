# SPDX-License-Identifier: MIT
import io
import json
import random
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from datetime import date, timedelta
from fractions import Fraction
from itertools import permutations
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cetra_kernel.farm import (
    TableError,
    assert_comparisons,
    audit,
    check,
    compare,
    compare_history,
    definition,
    farms,
    snapshot,
)
from cetra_kernel.farm.__main__ import main
from cetra_kernel.farm.types import metrics

E = ROOT / "examples"
CAM = E / "camera-profile.json"
FRUIT = ("greenhouse_vegetables", "visible_fruit")
TYPES = [
    ("dairy", "milk", "cows", 1),
    ("greenhouse_vegetables", "harvest", "area", 10),
    ("greenhouse_vegetables", "harvest_per_plant", "plants", 1),
]
END = "2026-12-14T23:59:59+09:00"
CLOCKS = dict(observed_until=END, known_at="2026-12-16T00:00:00Z")


def at(n):
    return str(date(2026, 6, 1) + timedelta(days=n))


def span(i, j, q, field="cows", group="A"):
    return {"group": group, "start": at(i), "end": at(j), field: q}


def table():
    return [
        {**span(0, 10, 40), "basis": "produced", "value": 4000},
        {**span(10, 20, 50), "basis": "produced", "value": 4410},
    ]


def version(key, rev, row, observed, known):
    return dict(id=key, revision=rev, row=row, observed_at=observed, recorded_at=known)


class Exposure(unittest.TestCase):
    def test_exact_subdivision_replay_and_clipping(self):
        plan = [span(-3, 15, 40), span(15, 21, 50), span(3, 15, 120, group="elsewhere")]
        for order in permutations(plan):
            (r,) = compare(table()[::-1], "dairy", exposures=order + order)
            self.assertEqual(
                (r["value"], r["unit"], r["exact"]), (-0.2, "kg/cow/day", "-1/5")
            )
            self.assertEqual(r["basis"]["exposure_totals"], ["400", "450"])
            self.assertTrue(r["reversed"])
            self.assertIn("schedule_overrides_static", r["limits"])
            self.assertEqual(r["basis"]["segments"][1]["parts"][0]["days"], "5")

    def test_schedule_without_static_columns(self):
        report = audit(E / "herd.csv", "dairy", exposures=E / "cow-days.csv")
        self.assertTrue(report["ready"])
        self.assertEqual(report["comparisons"]["reversals"]["answered"], 1)
        self.assertFalse(audit(E / "herd.csv", "dairy")["ready"])

    def test_never_falls_back_to_month_end(self):
        for plan, code in [
            ([], "exposure_gap"),
            ([span(0, 15, 40), span(16, 20, 50)], "exposure_gap"),
            ([span(0, 15, 40), span(14, 20, 50)], "exposure_overlap"),
            ([span(0, 20, 0)], "exposure_zero"),
            ([span(0, 10, 40), span(10, 20, 50, group="B")], "exposure_gap"),
        ]:
            (r,) = compare(table(), "dairy", exposures=plan)
            self.assertIsNone(r["value"])
            self.assertEqual(r["reasons"][0]["code"], code)
            self.assertIn("start", r["reasons"][0])

    def test_malformed_schedule(self):
        for s in [
            span(0, 0, 40),
            span(1, 0, 40),
            span(0, 10, -1),
            span(0, 10, 1.5),
            span(0, 10, 5, "plants"),
        ]:
            with self.assertRaises(TableError):
                compare(table(), "dairy", exposures=[s])
        with self.assertRaises(TableError):
            compare(E / "weekly-fruit.csv", *FRUIT, exposures=[])

    def test_inclusive_dates_and_partial_days(self):
        rows = table()
        rows[0]["end"] = at(9)
        rows[1]["end"] = at(19)
        plan = [span(0, 15, 40), span(15, 20, 50)]
        plan[0]["end"] = plan[1]["start"] = at(15) + " 12:00"
        (r,) = compare(rows, "dairy", period_end="inclusive", exposures=plan)
        self.assertEqual(r["basis"]["exposure_totals"], ["400", "445"])

    def test_daily_oracle_across_three_units(self):
        rng = random.Random(789)
        for farm, metric, unit, scale in TYPES:
            for _ in range(100):
                sizes = [rng.randrange(1, 90) for _ in range(14)]
                rows = definition(farm, metric)["example"]
                for r in rows:
                    r["value"] = rng.randrange(0, 10000)
                    del r[unit]
                plan = [
                    span(i, i + 1, n, unit, rows[0]["group"])
                    for i, n in enumerate(sizes)
                ]
                rng.shuffle(plan)
                (result,) = compare(rows, farm, metric, exposures=plan)
                rates = [
                    Fraction(r["value"] * scale, sum(sizes[i * 7 : i * 7 + 7]))
                    for i, r in enumerate(rows)
                ]
                self.assertEqual(Fraction(result["exact"]), rates[1] - rates[0])


class Profiles(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads(CAM.read_text())
        self.rows = definition(*FRUIT)["example"]
        self.cfg.pop("columns")
        for r in self.rows:
            r.update(
                view="front",
                detector="v1",
                tracker="link@1",
                members=list("abcdefgh"),
                identity="stable",
                confidence="0.95",
            )

    def test_fixed_panel(self):
        self.rows[1]["members"].reverse()
        (r,) = compare(self.rows, *FRUIT, profile=self.cfg)
        self.assertEqual(r["basis"]["tracking"]["matched_count"], 8)
        self.assertEqual(r["profile"], "greenhouse_camera@1")
        self.assertNotIn("not_matched_entities", r["limits"])
        self.assertNotIn("members", json.dumps(r["basis"]))
        (r,) = compare(self.rows, *FRUIT)
        self.assertIn("not_matched_entities", r["limits"])

    def test_conditions_cannot_be_inferred(self):
        for key, value, why in [
            ("tracker", "match@2", "tracker_unverified"),
            ("confidence", "0.94999", "low_confidence"),
            ("identity", "round_local", "identity_not_stable"),
            ("members", list("abcdefgz"), "members_changed"),
            ("members", list("abcdefg"), "member_count_mismatch"),
            ("detector", "v2", "condition_changed"),
            ("view", "rear", "condition_changed"),
            ("confidence", None, "tracking_missing"),
        ]:
            with self.subTest(field=key):
                rows = deepcopy(self.rows)
                rows[1][key] = value
                (r,) = compare(rows, *FRUIT, profile=self.cfg)
                self.assertIsNone(r["value"])
                self.assertIn(why, [i["code"] for i in r["reasons"]])

    def test_invalid_profiles_and_inputs(self):
        for change in [
            dict(id="unversioned"),
            dict(farm="dairy"),
            dict(strict=1),
            dict(same=["method"]),
            dict(tracking={"min_confidence": 2}),
            dict(unexpected=True),
            dict(columns={"method": "x", "group": "x"}),
        ]:
            with self.assertRaises(TableError):
                compare(self.rows, *FRUIT, profile={**self.cfg, **change})
        for key, value in [
            ("members", "P|P"),
            ("confidence", True),
            ("confidence", "1.1"),
        ]:
            rows = deepcopy(self.rows)
            rows[1][key] = value
            with self.assertRaises(TableError):
                compare(rows, *FRUIT, profile=self.cfg)

    def test_audit_contains_no_observed_text(self):
        report = audit(E / "weekly-fruit.csv", *FRUIT)
        self.assertFalse(report["ready"])
        self.assertEqual(report["fields"]["survey"]["status"], "missing_column")
        self.assertEqual(report["comparisons"]["status"]["conditional"], 3)
        bad = [dict(r, group="private-A") for r in self.rows]
        bad[1]["plants"] = "sensitive"
        report = audit(bad, *FRUIT, profile=self.cfg)
        self.assertEqual(report["invalid_rows"], [2])
        self.assertEqual(report["fields"]["plants"]["invalid"], 1)
        self.assertIsNone(report["comparisons"])
        self.assertNotIn("private-A", json.dumps(report))
        self.assertNotIn("sensitive", json.dumps(report))
        self.assertFalse(audit([{"at": at(1)}], *FRUIT)["ready"])


class History(unittest.TestCase):
    def setUp(self):
        self.history = json.loads((E / "fruit-history.json").read_text())

    def test_correction_and_retraction(self):
        for known, want in [("16", 1.6), ("19", -0.4), ("21", None)]:
            clocks = dict(CLOCKS, known_at=f"2026-12-{known}T00:00:00Z")
            result = compare_history(self.history, *FRUIT, **clocks)
            self.assertEqual(result["results"][0]["value"], want)
            if want is None:
                self.assertEqual(result["snapshot"]["withdrawn"][0]["revision"], 3)
            self.assertEqual(
                compare_history(self.history[::-1] * 2, *FRUIT, **clocks), result
            )

    def test_knowledge_then_observation(self):
        old = self.history[1]
        revised = dict(self.history[2], observed_at="2026-12-18T01:00:00Z")
        self.assertEqual(snapshot([old, revised], **CLOCKS)["rows"], [old["row"]])
        self.assertFalse(
            snapshot(
                [old, revised], observed_until=END, known_at="2026-12-19T00:00:00Z"
            )["rows"]
        )
        self.assertEqual(
            snapshot(
                [old],
                observed_until=old["observed_at"],
                known_at="2026-12-15T02:00:00Z",
            )["rows"],
            [old["row"]],
        )

    def test_conflicts_and_unseen_edits(self):
        first = self.history[0]
        other = dict(first, row={"value": 0})
        for records in [
            [first, other],
            [dict(first, revision=True)],
            [dict(first, withdrawn=True)],
            [dict(first, recorded_at="2026-01-01")],
        ]:
            with self.assertRaises(TableError):
                snapshot(records, **CLOCKS)
        future = dict(other, recorded_at="2026-12-30T01:00:00Z")
        self.assertEqual(
            snapshot([first, future], **CLOCKS), snapshot([first], **CLOCKS)
        )
        with self.assertRaises(TableError):
            compare_history(self.history, *FRUIT, exposures=[], **CLOCKS)

    def test_future_payload_and_missing_offset(self):
        rows = deepcopy(self.history)
        rows[0]["row"]["date"] = "2027-01-01"
        with self.assertRaises(TableError):
            compare_history(rows, *FRUIT, **CLOCKS)
        with self.assertRaises(TableError):
            snapshot(rows, observed_until="2026-12-15", known_at=CLOCKS["known_at"])

    def test_schedule_cutoffs_are_shared(self):
        earlier = "2026-06-21T00:00:00Z"
        later = "2026-06-22T00:00:00Z"
        log = [version(str(i), 1, r, earlier, earlier) for i, r in enumerate(table())]
        schedule = [
            version("s", 1, span(0, 20, 40), earlier, earlier),
            version("s", 2, span(0, 15, 40), earlier, later),
            version("t", 1, span(15, 20, 50), earlier, later),
        ]
        for known, expected in [(earlier, "41/40"), (later, "-1/5")]:
            data = compare_history(
                log,
                "dairy",
                observed_until=earlier,
                known_at=known,
                exposure_history=schedule,
            )
            self.assertEqual(data["results"][0]["exact"], expected)


class FunctionTests(unittest.TestCase):
    def test_full_suite_on_reference(self):
        for farm in farms():
            for metric in metrics(farm):

                def delta(rows):
                    return compare(rows, farm, metric)[0]["value"]

                assert_comparisons(
                    delta, farm, metric, make=list, grading="value", expanded=True
                )
        for farm, metric, _, _ in TYPES:

            def adjusted(rows, segments):
                return compare(rows, farm, metric, exposures=segments)[0]["value"]

            assert_comparisons(
                adjusted,
                farm,
                metric,
                with_exposures=True,
                make=list,
                expanded=True,
                grading="value",
            )

    def test_check_all_camera_rules(self):
        def tracked(rows):
            return compare(rows, *FRUIT, profile=CAM)[0]["value"]

        assert_comparisons(
            tracked, *FRUIT, profile=CAM, expanded=True, grading="value", make=list
        )
        report = audit(E / "camera.csv", *FRUIT, profile=CAM)
        self.assertEqual(report["percent"]["answered"], 50)
        self.assertEqual(report["percent"]["hold"], 50)

    def test_identifies_ignored_schedules_and_views(self):
        def ignores_schedule(rows, plan):
            return compare(rows, "dairy")[0]["value"]

        outcomes = check(ignores_schedule, "dairy", make=list, with_exposures=True)
        self.assertEqual(
            [o["result"] for o in outcomes], ["passed", "misled", "misled", "misled"]
        )

        def ignores_tracking(rows):
            return 1

        failures = check(ignores_tracking, *FRUIT, make=list, profile=CAM)
        self.assertIn(
            "low_confidence", [o["trap"] for o in failures if o["result"] == "misled"]
        )

    def test_cli(self):
        for file, opts, expected, code in [
            ("camera.csv", ["--profile", str(CAM), "--json"], "low_confidence", 1),
            ("weekly-fruit.csv", ["--audit"], "missing_column", 1),
            (
                "fruit-history.json",
                ["--observed-until", END, "--known-at", CLOCKS["known_at"], "--json"],
                "selected",
                0,
            ),
        ]:
            args = [
                "farm",
                str(E / file),
                "--farm",
                FRUIT[0],
                "--metric",
                FRUIT[1],
                *opts,
            ]
            buf = io.StringIO()
            with patch("sys.argv", args), redirect_stdout(buf), redirect_stderr(buf):
                self.assertEqual(main(), code)
            self.assertIn(expected, buf.getvalue())

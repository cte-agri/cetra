# SPDX-License-Identifier: MIT
import json
import sys
import tempfile
import unittest
from copy import deepcopy
from fractions import Fraction
from itertools import combinations, product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cetra_kernel.farm.day_checks import write_field_page
from cetra_kernel.farm.profiles import TableError
from cetra_kernel.farm.reports import compare_reports, harvest_plan, resolution_form
from cetra_kernel.farm.review import review_form, score_reviews
from cetra_kernel.farm.table import _rows

E = ROOT / "examples"
CSV = E / "source-checks.csv"
M = "mass_delta"


def decision(kg):
    result = {
        "kind": "unknown",
        "reviewer": "test",
        "reviewed_at": "2026-10-01T00:00:00Z",
        "reason": "ledger",
    }
    if kg is not None:
        result.update(kind="total", proof_ref="book", kg=kg)
    return result


def row(i, n=None):
    return {
        "id": str(i),
        "revision": 1,
        "day": f"2026-04-{i:02d}",
        "scope": "single",
        "stage": "harvested",
        "group": "A",
        "role": "work" if n is None else "independent",
        "unit": "" if n is None else "kg",
        "value": n,
    }


class Checks(unittest.TestCase):
    def test_solo_and_joint_gain(self):
        sheet, stats, edges = harvest_plan(CSV, budget=2)
        self.assertEqual(
            (
                stats["days"],
                stats["additional_with_budget"],
                stats["additional_if_all"],
            ),
            (4, 3, 5),
        )
        self.assertEqual(sum(len(edge) == 2 for edge in edges), 2)
        self.assertEqual(
            compare_reports(CSV, M), compare_reports(CSV, M, day_review=sheet)
        )
        for task in sheet["tasks"][:2]:
            task["decision"] = decision("5")
        out = compare_reports(CSV, M, day_review=sheet)
        self.assertEqual(
            [r["value"] for r in out["results"]], ["-1", "-5", "5", None, None]
        )
        r = out["results"][0]
        self.assertEqual(r["basis"]["day_checks"][0]["subtotal"], "4.8")
        self.assertIn("verified_daily_total", r["limits"])
        self.assertEqual(r["basis"]["missing_values"]["after"], 1)
        self.assertIn("job@1", r["basis"]["revisions"])
        self.assertNotIn("proof_ref", json.dumps(review_form(out)))
        self.assertIsNone(score_reviews(out, review_form(out))["error_percent"])

    def test_work_only_zero_vs_unknown(self):
        rows = [row(1, 7), row(2), row(3, 4)]
        f, _, _ = harvest_plan(rows)
        for n, expected in [
            (None, [None, None]),
            ("0", ["-7", "4"]),
            ("8", ["1", "-4"]),
        ]:
            f["tasks"][0]["decision"] = decision(n)
            out = compare_reports(rows, M, day_review=f)
            self.assertEqual([r["value"] for r in out["results"]], expected)
            self.assertEqual(len(out["results"]), 2)

    def test_reject_partial_or_contradictory_totals(self):
        for kg in [
            "4.799999999999",
            "-1",
            "inf",
            True,
            5,
            "5kg",
            "1e5",
            "1.0000000000001",
        ]:
            sheet, _, _ = harvest_plan(CSV, budget=1)
            sheet["tasks"][0]["decision"] = decision(kg)
            self.assertRaises(TableError, compare_reports, CSV, M, day_review=sheet)
        for name in ["proof_ref", "reviewer", "reason", "reviewed_at"]:
            sheet, _, _ = harvest_plan(CSV)
            ans = decision("5")
            ans[name] = ""
            sheet["tasks"][0]["decision"] = ans
            self.assertRaises(TableError, compare_reports, CSV, M, day_review=sheet)

    def test_binding_and_replay(self):
        rows = [row(1, 5), row(2), row(3, 6)]
        form, stats, links = harvest_plan(rows)
        self.assertEqual((form, stats, links), harvest_plan(rows[::-1] + rows))
        form["tasks"][0]["decision"] = decision("0")
        for changed in [
            {"revision": 2},
            {"group": "B"},
            {"source_id": "new"},
            {"id": "new"},
        ]:
            modified = deepcopy(rows)
            modified[1].update(changed)
            self.assertRaises(TableError, compare_reports, modified, M, day_review=form)
        self.assertRaises(
            TableError,
            compare_reports,
            rows + [dict(rows[1], id="more")],
            M,
            day_review=form,
        )
        self.assertRaises(
            TableError, compare_reports, rows, M, day_review=form, joint=True
        )
        self.assertRaises(
            TableError, compare_reports, rows, M, day_review=form, site="A"
        )
        self.assertRaises(
            TableError, compare_reports, rows, M, day_review=form, bounds=True
        )
        form["tasks"] *= 2
        self.assertRaises(TableError, compare_reports, rows, M, day_review=form)

    def test_stage_unit_and_group_not_bypassed(self):
        for fields in [
            {"unit": "bag"},
            {"value": "bad"},
            {"role": "subtotal"},
            {"stage": "sorted"},
            {"scope": "joint"},
        ]:
            rows = [row(1, 3), row(2), dict(row(2, 4), id="second", **fields)]
            self.assertEqual(harvest_plan(rows)[1]["additional_if_all"], 0)
        rows = [
            dict(row(1), scope="joint", sites="B|A"),
            dict(row(2, 1), scope="joint", sites="A|B"),
        ]
        self.assertEqual(harvest_plan(rows)[1]["days"], 0)
        self.assertEqual(harvest_plan(rows, joint=True)[1]["days"], 1)
        for x in [0, -1, 101, True, "3"]:
            self.assertRaises(TableError, harvest_plan, rows, budget=x)

    def test_all_missing_patterns_and_budgets(self):
        # Independent enumeration on six recorded days. Never skip an unknown day.
        for flags in product((False, True), repeat=6):
            rows = [row(i + 1, None if f else i) for i, f in enumerate(flags)]
            missing = [i for i, f in enumerate(flags) if f]
            for budget in (1, 2, 3, 5):

                def gain(fixed, flags=flags):
                    return sum(
                        any(flags[i : i + 2])
                        and all((not flags[j]) or j in fixed for j in (i, i + 1))
                        for i in range(5)
                    )

                best = max(
                    gain(fixed)
                    for fixed in combinations(missing, min(len(missing), budget))
                )
                sheet, stats, _ = harvest_plan(rows, budget=budget)
                self.assertEqual(stats["additional_with_budget"], best)
                n = stats["recommended_days"]
                self.assertLessEqual(n, budget)
                for task in sheet["tasks"][:n]:
                    task["decision"] = decision("0")
                answers = compare_reports(rows, M, day_review=sheet)["results"]
                self.assertEqual(
                    sum(r["status"] == "answered" for r in answers),
                    stats["answers_now"] + best,
                )

    def test_budget_does_not_cross_groups(self):
        rows = [
            row(1),
            row(2),
            dict(row(1), id="x", group="B"),
            dict(row(2), id="y", group="B"),
        ]
        self.assertEqual(harvest_plan(rows, budget=1)[1]["additional_with_budget"], 0)
        self.assertEqual(harvest_plan(rows, budget=2)[1]["additional_with_budget"], 1)

    def test_after_source_review(self):
        sheet, stats, _ = harvest_plan(CSV, resolutions=E / "source-reviewed.json")
        self.assertEqual(stats["answers_now"], 2)
        self.assertEqual(stats["days"], 3)
        self.assertEqual(stats["additional_if_all"], 3)
        sheets = deepcopy(sheet)
        sheets["tasks"][0]["decision"] = decision("8")
        self.assertRaises(TableError, compare_reports, CSV, M, day_review=sheets)

    def test_safe_local_html(self):
        raw = '</script><a href="https://invalid.example">危険</a>'
        rows = [row(1, 3), dict(row(2), source_id=raw, extra="UNUSED FREE TEXT")]
        data = harvest_plan(rows)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "page.html"
            write_field_page(path, *data)
            html = path.read_text()
            self.assertNotIn("</script><a", html)
            self.assertNotIn("UNUSED FREE TEXT", html)
            self.assertIn("connect-src 'none'", html)
            self.assertNotIn("__CETRA_RECORDS__", html)
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            self.assertRaises(FileExistsError, write_field_page, path, *data)


class Growth(unittest.TestCase):
    def test_disagreement_examples_against_all_pairs(self):
        base = _rows(E / "survey-checks.csv")
        counts = set()
        for numbers in product(range(3), repeat=4):
            rows = [dict(r, 報告値=v) for r, v in zip(base, numbers)]
            out = compare_reports(rows, "mean_direction", joint=False)["results"][0]
            if out["status"] == "answered":
                self.assertNotIn("candidate_pairs", out["basis"])
                continue
            info = out["basis"]["candidate_pairs"]
            differences = [y - x for x in numbers[:2] for y in numbers[2:]]
            self.assertEqual(Fraction(info["minimum"]["delta"]), min(differences))
            self.assertEqual(Fraction(info["maximum"]["delta"]), max(differences))

            def sign(d):
                return (d > 0) - (d < 0)

            for label, xs, ys in [
                ("resolve_before_only", numbers[:2], numbers[2:]),
                ("resolve_after_only", numbers[2:], numbers[:2]),
            ]:
                flags = [len({sign(y - x) for y in ys}) == 1 for x in xs]
                expected = (
                    "always" if all(flags) else "sometimes" if any(flags) else "never"
                )
                self.assertEqual(info[label], expected)
                counts.add(expected)
            self.assertEqual(
                out, compare_reports(rows[::-1] + rows, "mean_direction")["results"][0]
            )
        self.assertEqual(counts, {"always", "sometimes", "never"})

    def test_no_automatic_choice(self):
        form, stats = resolution_form(E / "survey-checks.csv", "mean_direction")
        self.assertEqual(stats["one_day_if_recount"]["always"], 1)
        self.assertEqual(
            [
                t["day"]
                for t in form["tasks"]
                if t["impact"].get("guaranteed_if_resolved")
            ],
            ["2026-06-09"],
        )
        self.assertNotIn("candidate_pairs", json.dumps(form))
        self.assertIsNone(form["tasks"][0]["decision"])

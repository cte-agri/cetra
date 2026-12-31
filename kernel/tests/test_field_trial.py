# SPDX-License-Identifier: MIT
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from fractions import Fraction
from itertools import permutations, product
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cetra_kernel.farm.profiles import TableError
from cetra_kernel.farm.reports import compare_reports, diagnose_reports, main
from cetra_kernel.farm.review import review_form, score_reviews, write_review
from cetra_kernel.farm.table import _rows

E = ROOT / "examples"
LEDGER = E / "report-ledger.csv"
PARTS = E / "site-amounts.csv"
MEANS = E / "survey-samples.csv"
CHOICES = E / "survey-choices.json"


def mass(i, v, **kw):
    row = {
        "id": str(i),
        "day": f"2026-07-{i:02}",
        "group": "AB",
        "revision": 1,
        "scope": "single",
        "role": "independent",
        "stage": "harvested",
        "unit": "kg",
        "value": v,
    }
    row.update(kw)
    return row


def compare(rows, **kw):
    return compare_reports(rows, "mass_delta", **kw)


def label(entry, expected, v=None):
    entry.update(
        expected=expected,
        value=v,
        reviewer="tester",
        reviewed_at="2026-08-01T08:00:00Z",
        reason="sample reference",
    )


class Ledger(unittest.TestCase):
    def test_latest_first_and_explicit_zero(self):
        rows = [
            mass(1, None, state="missing"),
            mass(1, 0, revision=2, state="zero"),
            mass(2, 6),
        ]
        for order in permutations(rows):
            report = compare([*order, rows[2]])
            self.assertEqual(
                report["excluded_rows"], {"older_revision": 1, "replay": 1}
            )
            self.assertEqual(report["current_values"]["zero"], 1)
            self.assertEqual(report["results"][0]["value"], "6")
            self.assertEqual(report["results"][0]["basis"]["revisions"], ["1@2", "2@1"])

    def test_tombstone_does_not_revive_old_value(self):
        rows = [mass(i, i, lifecycle="active") for i in range(1, 4)]
        rows.append({"id": "2", "revision": 2, "lifecycle": "voided"})
        out = compare(rows)
        self.assertEqual(out["excluded_rows"], {"older_revision": 1, "lifecycle": 1})
        self.assertEqual([r["value"] for r in out["results"]], ["2"])

    def test_reject_unsafe_states_and_conflicts(self):
        for r in (
            mass(1, 0, state="missing"),
            mass(1, 1, state="zero"),
            mass(1, None, state="zero"),
            mass(1, 2, missing_reason="not_read"),
            mass(1, 0, revision=-1),
            mass(1, 0, revision=True),
            mass(1, 1, _ref="bad"),
        ):
            self.assertRaises(TableError, compare, [r, mass(2, 2)])
        self.assertRaises(TableError, compare, [mass(1, 1), mass(1, 2)])
        self.assertRaises(
            TableError, compare, [mass(1, 1), mass(1, 2), mass(1, 3, revision=2)]
        )

    def test_duplicate_requires_explicit_current_reference(self):
        x, y, z = mass(1, 3), mass(1, 3, id="again"), mass(2, 7)
        self.assertEqual(compare([x, y, z])["results"][0]["value"], "1")
        y.update(duplicate_of="1@1")
        self.assertEqual(compare([x, y, z])["results"][0]["value"], "4")
        for bad in (
            dict(y, value=4),
            dict(y, duplicate_of="again@1"),
            dict(y, duplicate_of="1@2"),
        ):
            self.assertRaises(TableError, compare, [x, bad, z])
        self.assertRaises(TableError, compare, [x, y, z, dict(x, revision=2)])
        self.assertRaises(
            TableError, compare, [x, y, z, dict(y, id="third", duplicate_of="again@1")]
        )

    def test_allocated_site_can_reverse_group(self):
        a = compare(LEDGER, site="A", allocations=PARTS)
        b = compare(LEDGER, site="B", allocations=PARTS)
        total = compare(LEDGER, joint=True)
        self.assertEqual([v["value"] for v in a["results"]], ["-2", "-15", None])
        self.assertEqual([v["value"] for v in b["results"]], ["5", "-12", None])
        self.assertEqual(total["results"][0]["value"], "3")
        self.assertIn("allocation_missing", a["results"][-1]["reasons"])
        self.assertEqual(a["results"][0]["basis"]["duplicates"], ["copy@1"])
        self.assertEqual(a["results"][0]["basis"]["allocations"]["h2@1"]["unit"], "g")

    def test_conservation_for_every_split(self):
        for x, y in product(range(6), repeat=2):
            rows = [mass(i, 5, scope="joint", sites="A|B") for i in (1, 2)]
            parts = [
                {"ref": f"{i}@1", "site": site, "value": qty, "unit": "g"}
                for i, portion in enumerate((x, y), 1)
                for site, qty in (("A", portion * 1000), ("B", (5 - portion) * 1000))
            ]
            values = [
                Fraction(
                    compare(rows, site=site, allocations=parts)["results"][0]["value"]
                )
                for site in ("A", "B")
            ]
            self.assertEqual(values, [y - x, x - y])

    def test_bad_allocations(self):
        parts = _rows(PARTS)
        for wrong in (
            parts[1:],
            parts + [parts[0]],
            [dict(parts[0], site="Z")] + parts[1:],
            [dict(parts[0], value="15")] + parts[1:],
            [dict(parts[0], ref="h1@1")] + parts[1:],
            [dict(parts[0], value="-1")] + parts[1:],
        ):
            self.assertRaises(TableError, compare, LEDGER, site="A", allocations=wrong)
        self.assertRaises(
            TableError, compare, LEDGER, site="A", allocations=parts, joint=True
        )
        self.assertRaises(TableError, compare, LEDGER, allocations=parts)

    def test_missing_allocations_never_become_zero(self):
        parts = _rows(PARTS)[2:]
        out = compare_reports(
            LEDGER, "mass_direction", bounds=True, allocations=parts, site="A"
        )
        self.assertIn("allocation_missing", out["results"][0]["reasons"])
        self.assertIsNone(out["results"][0]["value"])
        self.assertEqual(out["results"][1]["value"], "decreased")

    def test_source_overlap_and_roster(self):
        rows = [mass(i, 2, scope="joint", sites="A|B") for i in (1, 2)]
        parts = [
            {"ref": f"{i}@1", "site": s, "unit": "kg", "value": 1}
            for i in (1, 2)
            for s in "AB"
        ]
        rows.append(mass(1, 1, group="A", id="direct"))
        self.assertIn(
            "scope_overlap",
            compare(rows, site="A", allocations=parts)["results"][0]["reasons"],
        )
        rows[0]["sites"] = "A|C"
        self.assertRaises(TableError, compare, rows, joint=True)


class Survey(unittest.TestCase):
    def test_three_distinct_questions(self):
        self.assertEqual(
            compare_reports(MEANS, "mean_direction")["results"][0]["status"], "hold"
        )
        pooled = compare_reports(MEANS, "pooled_mean_direction")["results"][0]
        self.assertEqual(pooled["exact_delta"], "-11/5")
        self.assertEqual(pooled["direction"], "decreased")
        selected = compare_reports(MEANS, "mean_direction", selections=CHOICES)
        self.assertEqual(selected["results"][0]["exact_delta"], "1")
        self.assertEqual(selected["excluded_rows"], {"rejected": 2})
        self.assertEqual(len(selected["results"][0]["basis"]["choices"]), 2)

    def test_denominator_and_disjointness(self):
        for field, v, reason in [
            ("標本数", 0, "sample_count_missing"),
            ("標本数", None, "sample_count_missing"),
            ("標本数", "1.5", "sample_count_missing"),
            ("重複なし", "no", "disjoint_unconfirmed"),
        ]:
            rows = _rows(MEANS)
            rows[0][field] = v
            r = compare_reports(rows, "pooled_mean_direction")["results"][0]
            self.assertIn(reason, r["reasons"])
            self.assertIsNone(r["value"])

    def test_stale_selection(self):
        for key, v in [("版", "2"), ("指標版", "v2"), ("測定方法", "camera")]:
            rows = _rows(MEANS)
            rows[1][key] = v
            self.assertRaises(
                TableError, compare_reports, rows, "mean_direction", selections=CHOICES
            )
        rows = _rows(MEANS)
        rows.append(dict(rows[1], 明細ID="unexpected"))
        self.assertRaises(
            TableError, compare_reports, rows, "mean_direction", selections=CHOICES
        )
        choices = json.loads(CHOICES.read_text())
        self.assertRaises(
            TableError,
            compare_reports,
            MEANS,
            "mean_direction",
            selections=choices + choices,
        )

    def test_untagged_ledgers_cannot_use_implicit_revision_for_decisions(self):
        rows = _rows(MEANS)
        for r in rows:
            del r["版"]
        self.assertRaises(
            TableError, compare_reports, rows, "mean_direction", selections=CHOICES
        )


class Reviews(unittest.TestCase):
    def setUp(self):
        self.report = compare(LEDGER, site="A", allocations=PARTS)
        self.form = review_form(self.report)

    def test_blind_and_unlabeled(self):
        for item in self.form["cases"]:
            self.assertIsNone(item["value"])
            self.assertIsNone(item["expected"])
            self.assertFalse(
                {"status", "direction", "reasons", "possible_delta", "limits"}
                & item.keys()
            )
        score = score_reviews(self.report, self.form)
        self.assertIsNone(score["error_percent"])
        self.assertEqual(score["unlabeled"], 3)

    def test_labels_and_errors(self):
        for expected, value, outcome in [
            ("answered", "-2.0", "match"),
            ("answered", "-2/1", "match"),
            ("answered", "2", "wrong_value"),
            ("hold", None, "unsupported"),
        ]:
            label(self.form["cases"][0], expected, value)
            result = score_reviews(self.report, self.form)
            self.assertEqual(result["outcomes"][outcome], 1)
            self.assertEqual(result["unlabeled"], 2)
        label(self.form["cases"][2], "answered", "1")
        self.assertEqual(score_reviews(self.report, self.form)["outcomes"]["missed"], 1)
        label(self.form["cases"][1], "answered", "-15")
        self.assertEqual(score_reviews(self.report, self.form)["error_percent"], 66.67)
        self.assertNotIn("tester", json.dumps(score_reviews(self.report, self.form)))

    def test_conditional_is_not_certain(self):
        out = compare_reports(
            E / "reported-mass.csv", "mass_direction", joint=True, bounds=True
        )
        sheet = review_form(out)
        label(sheet["cases"][1], "answered", "increased")
        self.assertEqual(score_reviews(out, sheet)["outcomes"]["wrong_strength"], 1)
        label(sheet["cases"][1], "conditional", "increased")
        self.assertEqual(score_reviews(out, sheet)["error_percent"], 0)

    def test_stale_references_and_incremental_review(self):
        for case, value in zip(self.form["cases"], ["-2", "-15", None]):
            label(case, "answered" if value else "hold", value)
        rows = _rows(LEDGER)
        rows[-1]["版"] = "2"
        fresh = compare(rows, site="A", allocations=PARTS)
        self.assertRaises(TableError, score_reviews, fresh, self.form)
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / "labels.json"
            self.assertEqual(
                write_review(fresh, dest, previous=self.form),
                {"cases": 3, "retired": 1, "carried": 2},
            )
            self.assertEqual(score_reviews(fresh, dest)["labeled"], 2)
            self.assertRaises(FileExistsError, write_review, fresh, dest)
            self.assertEqual(dest.stat().st_mode & 0o077, 0)

    def test_no_partial_or_duplicate_labels(self):
        for patch_data in [
            {"reason": "unconfirmed"},
            {"expected": "hold"},
            {"group": "other"},
        ]:
            form = deepcopy(self.form)
            form["cases"][0].update(patch_data)
            self.assertRaises(TableError, score_reviews, self.report, form)
        self.form["cases"].append(self.form["cases"][0])
        self.assertRaises(TableError, score_reviews, self.report, self.form)


class Diagnostics(unittest.TestCase):
    def test_missing_ambiguous_and_custom_heading(self):
        rows = [{"日付": "2026-01-01", "重量": 6, "数量": 5}]
        info = diagnose_reports(rows, "mass_delta")
        self.assertEqual(info["ambiguous_columns"], ["value"])
        self.assertIn("unit", info["missing_columns"])
        rows = _rows(LEDGER)
        for r in rows:
            r["custom"] = r.pop("重量")
        info = diagnose_reports(
            rows, "mass_delta", columns={"value": "custom"}, joint=True
        )
        self.assertEqual(
            info["current_values"],
            {"zero": 1, "missing": 1, "measured": 2, "invalid": 0},
        )
        self.assertEqual(info["next"][0]["only_blocker"], 1)
        self.assertNotIn("h1@", json.dumps(info))

    def test_shift_jis_and_cli(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "sample.csv"
            path.write_bytes(LEDGER.read_text().encode("cp932"))
            stdout = io.StringIO()
            args = [
                "cmd",
                str(path),
                "--question",
                "mass_delta",
                "--diagnose",
                "--joint",
            ]
            with patch.object(sys, "argv", args), redirect_stdout(stdout):
                self.assertEqual(main(), 1)
            self.assertEqual(json.loads(stdout.getvalue())["comparisons"]["pairs"], 3)
            path.write_text("private,secret\nfoo,bar\n")
            stdout = io.StringIO()
            with patch.object(sys, "argv", args), redirect_stdout(stdout):
                self.assertEqual(main(), 2)
            self.assertNotIn("private", stdout.getvalue())

    def test_shape_error_no_sensitive_cells(self):
        info = diagnose_reports([mass(1, 1, day="bad-value")], "mass_delta")
        self.assertEqual(info["input_row"], 1)
        self.assertNotIn("bad-value", json.dumps(info))


class DailyTotals(unittest.TestCase):
    def test_caller_declares_unit_and_scope(self):
        sample = E / "daily-kg.csv"
        diagnosis = diagnose_reports(sample, "mass_delta")
        self.assertTrue(diagnosis["daily_kg_layout"])
        self.assertIn("unit", diagnosis["missing_columns"])
        diagnosis = diagnose_reports(sample, "mass_delta", daily_kg=True)
        self.assertEqual(diagnosis["comparisons"]["pairs"], 4)
        self.assertEqual(diagnosis["current_values"]["zero"], 1)
        result = compare(sample, daily_kg=True)
        self.assertEqual(
            [r["value"] for r in result["results"]], ["-14", None, None, "2"]
        )
        self.assertEqual(
            result["results"], compare(_rows(sample)[::-1], daily_kg=True)["results"]
        )

    def test_no_silent_unit_or_duplicate_override(self):
        data = _rows(E / "daily-kg.csv")
        self.assertRaises(TableError, compare, data + [data[0]], daily_kg=True)
        self.assertRaises(
            TableError, compare, [dict(row, 単位="t") for row in data], daily_kg=True
        )
        self.assertRaises(TableError, compare, data, daily_kg=True, joint=True)
        self.assertRaises(
            TableError, compare_reports, data, "mean_direction", daily_kg=True
        )

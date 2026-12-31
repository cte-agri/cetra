# SPDX-License-Identifier: MIT
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from itertools import permutations, product
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cetra_kernel.farm.profiles import TableError, read_json
from cetra_kernel.farm.reports import compare_reports, main, resolution_form
from cetra_kernel.farm.review import review_form, score_reviews, write_review
from cetra_kernel.farm.table import _rows

E = ROOT / "examples"
M = "mass_delta"
P = "pooled_mean_direction"
A = "mean_direction"
HARVEST = E / "source-checks.csv"
SURVEY = E / "survey-checks.csv"
REVIEWED = E / "source-reviewed.json"
GROWTH = E / "survey-reviewed.json"


def decision(kind, **kwargs):
    return dict(
        kind=kind,
        reviewer="field",
        reviewed_at="2026-03-02T06:00:00Z",
        reason="checked",
        **kwargs,
    )


def mass(day, source, *, work=False):
    return {
        "group": "A",
        "scope": "single",
        "day": f"2026-01-{day:02d}",
        "id": source + ("-w" if work else "-m"),
        "revision": 1,
        "stage": "harvested",
        "role": "work" if work else "independent",
        "unit": "" if work else "kg",
        "value": None if work else day,
        "source_id": source,
    }


def include(sheet):
    for task in sheet["tasks"]:
        task["decision"] = decision(
            "included", covered_by={w: task["weights"] for w in task["work"]}
        )
    return sheet


def answers(rows, sheet):
    result = compare_reports(rows, M, resolutions=sheet)
    return sum(r["status"] == "answered" for r in result["results"])


class WorkRecords(unittest.TestCase):
    def setUp(self):
        self.rows = [mass(1, "x"), mass(2, "y"), mass(2, "y", work=True), mass(3, "z")]
        self.form, self.stats = resolution_form(self.rows, M)

    def test_work_missing_zero(self):
        sheet, stats = resolution_form(HARVEST, M)
        self.assertEqual(stats["other_missing_rows"], 1)
        self.assertEqual(stats["linked_work_rows"], 3)
        self.assertEqual(stats["additional_by_checks_needed"], {1: 3, 2: 1})
        self.assertEqual([t["impact"]["alone"] for t in sheet["tasks"]], [2, 1, 0])
        self.assertEqual(
            compare_reports(HARVEST, M), compare_reports(HARVEST, M, resolutions=sheet)
        )
        report = compare_reports(HARVEST, M, resolutions=REVIEWED)
        self.assertEqual(
            [r["value"] for r in report["results"]], ["-6/5", "-24/5", None, None, None]
        )
        self.assertEqual(report["excluded_rows"]["included_work"], 1)
        self.assertEqual(
            report["results"][0]["basis"]["record_checks"][0]["work"], ["job@1"]
        )
        self.assertEqual(report["current_values"]["zero"], 1)
        self.assertEqual(len(report["results"]), 5)

    def test_bound_requires_independence(self):
        q = "mass_direction"
        self.assertEqual(
            compare_reports(self.rows, q, bounds=True)["results"][0]["status"], "hold"
        )
        self.form["tasks"][0]["decision"] = decision("unknown")
        self.assertEqual(
            compare_reports(self.rows, q, bounds=True, resolutions=self.form)[
                "results"
            ][0]["status"],
            "hold",
        )
        self.form["tasks"][0]["decision"] = decision("separate")
        self.assertEqual(
            compare_reports(self.rows, q, bounds=True, resolutions=self.form)[
                "results"
            ][0]["status"],
            "conditional",
        )
        self.assertEqual(answers(self.rows, self.form), 0)
        self.assertEqual(
            compare_reports(self.rows, q, resolutions=include(self.form))["results"][0][
                "status"
            ],
            "answered",
        )

    def test_source_identity_not_enough(self):
        for changes in [
            {"group": "B"},
            {"source_id": "x"},
            {"source_id": ""},
            {"stage": "packed"},
            {"day": "2026-02-20"},
            {"scope": "joint"},
            {"crop": "b"},
        ]:
            rows = deepcopy(self.rows)
            rows[1]["crop"] = "a"
            rows[2].update(changes)
            self.assertFalse(resolution_form(rows, M)[0]["tasks"])
        for changes in [
            {"unit": "box"},
            {"value": "-1"},
            {"role": "subtotal"},
            {"value": "bad"},
        ]:
            rows = deepcopy(self.rows)
            rows[1].update(changes)
            self.assertFalse(resolution_form(rows, M)[0]["tasks"])

    def test_revised_and_voided_and_duplicate(self):
        sheet = include(self.form)
        for i in (1, 2):
            rows = self.rows + [dict(self.rows[i], revision=2)]
            self.assertRaises(TableError, answers, rows, sheet)
            amended = deepcopy(self.rows)
            amended[1]["value"] = 999
            self.assertRaises(TableError, answers, amended, sheet)
            rows = [dict(r, lifecycle="active") for r in rows]
            rows[-1]["lifecycle"] = "voided"
            self.assertRaises(TableError, answers, rows, sheet)
        sheet["tasks"] *= 2
        self.assertRaises(TableError, answers, self.rows, sheet)

    def test_partial_coverage_foreign_and_unverified(self):
        rows = self.rows + [dict(self.rows[2], id="another")]
        sheet, _ = resolution_form(rows, M)
        for changes in [
            {},
            {"y-w@1": ["y-m@1"]},
            {"y-w@1": [], "another@1": ["y-m@1"]},
            {"another@1": ["z-m@1"], "y-w@1": ["y-m@1"]},
            {"another@1": ["y-m@1", "y-m@1"], "y-w@1": ["y-m@1"]},
        ]:
            sheet["tasks"][0]["decision"] = decision("included", covered_by=changes)
            self.assertRaises(TableError, answers, rows, sheet)
        self.assertEqual(answers(rows, include(sheet)), 2)
        for k, v in [
            ("reviewer", ""),
            ("reason", None),
            ("reviewed_at", "2026-12-31"),
            ("kind", "approve"),
        ]:
            invalid = deepcopy(sheet)
            invalid["tasks"][0]["decision"][k] = v
            self.assertRaises(TableError, answers, rows, invalid)

    def test_work_cannot_claim_quantity(self):
        for patch_row in [{"unit": "kg"}, {"value": 0}, {"source_id": " " + "x"}]:
            rows = deepcopy(self.rows)
            rows[2].update(patch_row)
            self.assertRaises(TableError, compare_reports, rows, M)
        rows = [{k: v for k, v in r.items() if k != "revision"} for r in self.rows]
        self.assertRaises(TableError, resolution_form, rows, M)

    def test_missing_independent_never_converted(self):
        self.rows[2]["role"] = "independent"
        sheet, counts = resolution_form(self.rows, M)
        self.assertEqual(counts["other_missing_rows"], 1)
        self.assertEqual(answers(self.rows, sheet), 0)
        self.assertFalse(sheet["tasks"])

    def test_rank_vs_individual_and_joint_recalculation(self):
        # Up to two sources per day plus an independent missing amount.
        for sizes in product(range(3), repeat=3):
            for missing in (True, False):
                rows = []
                for i, n in enumerate(sizes, 1):
                    rows.append(mass(i, str(i)))
                    for j in range(n):
                        src = f"{i}-{j}"
                        rows.extend([mass(i, src), mass(i, src, work=True)])
                if missing:
                    rows.append(dict(mass(2, "blank"), value=None))
                sheet, stats = resolution_form(rows, M)
                initial = stats["answers_now"]
                for task in sheet["tasks"]:
                    solo = dict(sheet, tasks=[deepcopy(task)])
                    self.assertEqual(
                        answers(rows, include(solo)) - initial, task["impact"]["alone"]
                    )
                self.assertEqual(
                    answers(rows, include(sheet)) - initial,
                    stats["additional_if_all_included"],
                )

    def test_order_replay_and_projection(self):
        expected = compare_reports(
            self.rows, M, resolutions=include(deepcopy(self.form))
        )
        for rows in permutations(self.rows):
            replay = list(rows) + [rows[1]]
            self.assertEqual(resolution_form(replay, M), (self.form, self.stats))
            self.assertEqual(
                compare_reports(replay, M, resolutions=include(deepcopy(self.form)))[
                    "results"
                ],
                expected["results"],
            )
        self.assertRaises(
            TableError, compare_reports, self.rows, M, site="A", resolutions=self.form
        )

    def test_dependencies_and_blinding(self):
        form, _ = resolution_form(HARVEST, M)
        linked = form["tasks"][2]["impact"]["comparisons"][0]["also_requires"]
        self.assertEqual(linked, [{"day": "2026-06-04", "source_id": "D4"}])
        report = compare_reports(HARVEST, M, resolutions=REVIEWED)
        review = review_form(report)
        self.assertIn("job@1", review["cases"][0]["lines"])
        self.assertNotIn("included", json.dumps(review))
        reviewed = read_json(REVIEWED)
        for task in reviewed["tasks"]:
            task["impact"] = {"alone": 1000}
        self.assertEqual(compare_reports(HARVEST, M, resolutions=reviewed), report)

    def test_updated_check_retires_only_affected_labels(self):
        r = compare_reports(HARVEST, M, resolutions=REVIEWED)
        checks = read_json(REVIEWED)
        checks["tasks"][0]["decision"]["reason"] = "changed"
        other = compare_reports(HARVEST, M, resolutions=checks)
        self.assertEqual(0, score_reviews(r, E / "source-labels.json")["errors"])
        self.assertRaises(TableError, score_reviews, other, E / "source-labels.json")
        with tempfile.TemporaryDirectory() as folder:
            result = write_review(
                other, Path(folder) / "labels.json", previous=E / "source-labels.json"
            )
            self.assertEqual(result, {"cases": 5, "carried": 3, "retired": 2})


class SurveyRecords(unittest.TestCase):
    def test_one_recount_then_distinct_samples(self):
        sheet, stats = resolution_form(SURVEY, P)
        self.assertEqual(stats["tasks"], 2)
        self.assertEqual(
            compare_reports(SURVEY, P, resolutions=sheet)["results"][0]["status"],
            "hold",
        )
        r = compare_reports(SURVEY, P, resolutions=GROWTH)
        self.assertEqual(r["excluded_rows"], {"rejected": 1})
        point = r["results"][0]
        self.assertEqual(point["value"], "increased")
        self.assertEqual(point["exact_delta"], "1")
        self.assertEqual(
            point["basis"]["sample_counts"], {"b@2": 8, "c@1": 1, "d@1": 3}
        )
        self.assertEqual(len(point["basis"]["record_checks"]), 2)

    def test_disjoint_samples_cannot_be_repeats(self):
        rows = _rows(SURVEY)
        rows[0]["重複なし"] = "yes"
        sheet, _ = resolution_form(rows, A)
        sheet["tasks"][0]["decision"] = decision("repeat", accepted="a@1")
        self.assertRaises(TableError, compare_reports, rows, A, resolutions=sheet)

    def test_no_assumed_counts_or_matching(self):
        rows = _rows(SURVEY)
        for change in [{"重複なし": "no"}, {"標本数": "8"}, {"指標版": "2"}]:
            src = deepcopy(rows)
            src[-1].update(change)
            form, _ = resolution_form(src, P)
            for t, d in zip(form["tasks"], read_json(GROWTH)["tasks"]):
                t["decision"] = d["decision"]
            self.assertRaises(TableError, compare_reports, src, P, resolutions=form)
        for counts in [
            {},
            {"c@1": 0, "d@1": 3},
            {"c@1": 1, "d@1": True},
            {"b@2": 1, "d@1": 2},
        ]:
            sheet = read_json(GROWTH)
            sheet["tasks"][1]["decision"]["sample_counts"] = counts
            self.assertRaises(TableError, compare_reports, SURVEY, P, resolutions=sheet)

    def test_mean_and_pool_are_distinct(self):
        sheet, _ = resolution_form(SURVEY, A)
        sheet["tasks"][0]["decision"] = decision("repeat", accepted="b@2")
        sheet["tasks"][1]["decision"] = decision("repeat", accepted="c@1")
        r = compare_reports(SURVEY, A, resolutions=sheet)
        self.assertEqual(r["results"][0]["value"], "decreased")
        self.assertRaises(TableError, compare_reports, SURVEY, P, resolutions=sheet)
        self.assertRaises(
            TableError, compare_reports, SURVEY, A, resolutions=sheet, selections=[]
        )
        sheet["tasks"][1]["decision"] = decision("unknown")
        self.assertIn(
            "survey_unresolved",
            compare_reports(SURVEY, A, resolutions=sheet)["results"][0]["reasons"],
        )

    def test_single_needs_count(self):
        rows = _rows(SURVEY)[::2]
        sheet, _ = resolution_form(rows, P)
        for t in sheet["tasks"]:
            t["decision"] = decision("single", sample_counts={t["surveys"][0]: 5})
        self.assertEqual(answers_for_pool(rows, sheet), "decreased")
        rows[-1]["報告値"] = 42
        self.assertRaises(TableError, answers_for_pool, rows, sheet)

    def test_direction_errors_only_on_comparable_labels(self):
        report = compare_reports(HARVEST, M, resolutions=REVIEWED)
        no_labels = score_reviews(report, review_form(report))
        self.assertIsNone(no_labels["direction_checks"]["error_percent"])
        gold = read_json(E / "source-labels.json")
        gold["cases"][0]["value"] = "1"
        gold["cases"][1]["value"] = "0"
        gold["cases"][2].update(expected="answered", value="1")
        score = score_reviews(report, gold)
        self.assertEqual(
            score["direction_checks"],
            {"compared": 2, "reversed": 1, "zero_mismatch": 1, "error_percent": 100},
        )
        self.assertEqual(score["expected_by_observed"]["answered"]["hold"], 1)
        self.assertEqual(score["outcomes"]["missed"], 1)
        self.assertNotIn("demo", json.dumps(score))

    def test_private_cli(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "form.json"
            args = [
                "program",
                str(HARVEST),
                "--question",
                M,
                "--resolution-template",
                str(path),
                "--summary",
            ]
            with (
                patch.object(sys, "argv", args),
                redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(main(), 0)
            self.assertNotIn("job@", output.getvalue())
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            self.assertEqual(read_json(path), resolution_form(HARVEST, M)[0])
            with (
                patch.object(sys, "argv", args),
                unittest.mock.patch("sys.stderr", new=io.StringIO()),
            ):
                self.assertEqual(main(), 2)


def answers_for_pool(rows, sheet):
    return compare_reports(rows, P, resolutions=sheet)["results"][0]["value"]

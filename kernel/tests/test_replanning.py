# SPDX-License-Identifier: MIT
"""Independent exhaustive check of remaining budgets, including the offline planner."""

import csv
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from itertools import combinations, product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from cetra_kernel.farm import TableError
from cetra_kernel.farm.reports import compare_reports, harvest_plan
from test_day_checks import CSV, M, decision, row


def best(states, budget):
    """Enumerate all feasible choices directly on original dates, without plan edges."""
    done = {i for i, s in enumerate(states) if s in ("known", "total")}
    pending = [i for i, s in enumerate(states) if s == "open"]
    left = max(0, budget - sum(s in ("unknown", "total") for s in states))

    def coverage(chosen):
        return sum(i - 1 in chosen and i in chosen for i in range(1, len(states)))

    now = coverage(done)
    gain, _, chosen = min(
        (now - coverage(done.union(picks)), size, picks)
        for size in range(min(left, len(pending)) + 1)
        for picks in combinations(pending, size)
    )
    return now, -gain, tuple(sorted(chosen, key=lambda i: not ({i - 1, i + 1} & done)))


def scenarios():
    for states in product(("known", "open", "total", "unknown"), repeat=4):
        rows = [row(i + 1, i if s == "known" else None) for i, s in enumerate(states)]
        sheet, _, _ = harvest_plan(rows)

        for task in sheet["tasks"]:
            state = states[int(task["day"][-2:]) - 1]
            if state in ("total", "unknown"):
                task["decision"] = decision("3" if state == "total" else None)
        for budget in (1, 2, 3, 4):
            plan, stats, edges = harvest_plan(rows, budget=budget, day_review=sheet)
            tasks = plan["tasks"]
            labels = [int(t["day"][-2:]) - 1 for t in tasks]
            order = sorted(range(len(tasks)), key=labels.__getitem__)
            yield states, budget, tasks, stats, edges, labels, order


class AdaptivePlan(unittest.TestCase):
    def test_exhaustive(self):
        for states, budget, tasks, stats, _, labels, _ in scenarios():
            expected = best(states, budget)
            self.assertEqual(
                (
                    stats["answers_now"],
                    stats["additional_with_budget"],
                    tuple(labels[: stats["recommended_days"]]),
                ),
                expected,
                (states, budget),
            )
            self.assertEqual(stats["unavailable_days"], states.count("unknown"))
            self.assertEqual(
                stats["remaining_budget"],
                max(0, budget - states.count("unknown") - states.count("total")),
            )

    @unittest.skipUnless(
        shutil.which("node"), "Node is optional for local Python tests"
    )
    def test_offline_planner_against_enumeration(self):
        # Run only the static planner function. Synthetic task data enters through stdin.
        page = (ROOT / "cetra_kernel/farm/field.html").read_text()
        function = page[page.index("function planDays(") : page.index("let plan\n")]
        runner = (
            function
            + """
const cases=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
console.log(JSON.stringify(cases.map(([tasks,edges,order,budget,labels])=>{
 const p=planDays(tasks,edges,order,budget)
 return [p.gain,p.additional,[...p.picks].map(i=>labels[i])]
})))
"""
        )
        inputs, expected = [], []
        for states, budget, tasks, stats, edges, labels, order in scenarios():
            # Start from calendar order, without giving JS the Python recommendations.
            tasks = [{"decision": tasks[i]["decision"]} for i in order]
            edges = [[order.index(j) for j in edge] for edge in edges]
            inputs.append(
                [tasks, edges, list(range(len(order))), budget, sorted(labels)]
            )
            now, gain, picks = best(states, budget)
            expected.append([now - stats["answers_initial"], gain, list(picks)])
        answer = subprocess.check_output(
            ["node", "-e", runner], input=json.dumps(inputs), text=True
        )
        self.assertEqual(json.loads(answer), expected)

    def test_failed_attempt_and_replay(self):
        rows = [row(1, 1), row(2), row(3), row(4), row(5, 5)]
        sheet, _, _ = harvest_plan(rows, budget=2)
        self.assertEqual([t["day"][-2:] for t in sheet["tasks"][:2]], ["02", "03"])
        sheet["tasks"][0]["decision"] = decision(None)
        snapshot = json.dumps(sheet)
        form, stats, _ = harvest_plan(rows[::-1] + rows, budget=2, day_review=sheet)
        self.assertEqual(json.dumps(sheet), snapshot)
        self.assertEqual(form["tasks"][0]["day"], "2026-04-04")
        self.assertEqual(stats["additional_with_budget"], 1)
        form["tasks"][0]["decision"] = decision("3")
        final, stats, _ = harvest_plan(rows, budget=2, day_review=form)
        self.assertEqual(
            (
                stats["remaining_budget"],
                stats["recommended_days"],
                stats["answers_now"],
            ),
            (0, 0, 1),
        )
        self.assertEqual(
            [r["value"] for r in compare_reports(rows, M, day_review=final)["results"]],
            [None, None, None, "2"],
        )
        rows[1]["revision"] = 2
        with self.assertRaises(TableError):
            harvest_plan(rows, day_review=form)

    def test_multiple_houses_stay_independent(self):
        rows = [
            dict(row(i, v), id=house + str(i), group=house)
            for house in ["A", "B"]
            for i, v in enumerate((2, None, 3), 1)
        ]
        sheet, _, _ = harvest_plan(rows, budget=2)
        sheet["tasks"][0]["decision"] = decision(None)
        sheet, stats, _ = harvest_plan(rows, budget=2, day_review=sheet)
        self.assertEqual(sheet["tasks"][0]["group"], "B")
        self.assertEqual(stats["additional_with_budget"], 2)
        self.assertEqual(stats["unresolved"], {"day_unconfirmed": 2})

    def test_cli_resume_without_identifiers_in_summary(self):
        rows = [row(1, 1), row(2), row(3), row(4), row(5, 5)]
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            source = d / "rows.csv"
            with source.open("w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=rows[0])
                writer.writeheader()
                writer.writerows(rows)
            sheet, _, _ = harvest_plan(source, budget=2)
            sheet["tasks"][0]["decision"] = decision(None)
            review = d / "review.json"
            review.write_text(json.dumps(sheet))
            args = [
                sys.executable,
                "-m",
                "cetra_kernel.farm.reports",
                str(source),
                "--question",
                M,
                "--budget",
                "2",
                "--day-review",
                str(review),
            ]
            result = subprocess.check_output(
                args + ["--plan-days"], cwd=ROOT, text=True
            )
            self.assertNotIn("2026-", result)
            self.assertNotIn("reviewer", result)
            self.assertEqual(json.loads(result)["additional_with_budget"], 1)
            html = d / "field.html"
            self.assertEqual(
                result,
                subprocess.check_output(
                    args + ["--field-sheet", str(html)], cwd=ROOT, text=True
                ),
            )
            self.assertIn("確認不可", html.read_text())


class ReviewWarnings(unittest.TestCase):
    def test_recheck_keeps_answer_and_evidence(self):
        sheet, _, _ = harvest_plan(CSV, budget=2)
        sheet["tasks"][0]["decision"] = decision("500")
        out = compare_reports(CSV, M, day_review=sheet)["results"]
        self.assertEqual((out[0]["status"], out[0]["value"]), ("answered", "494"))
        self.assertIn("recheck_total_scale", out[0]["limits"])
        self.assertEqual(
            [w["reference"] for w in out[0]["basis"]["scale_checks"]],
            ["subtotal", "2026-06-01"],
        )
        self.assertEqual(len(out[1]["basis"]["scale_checks"]), 1)
        self.assertNotIn("recheck_total_scale", out[2]["limits"])

    def test_exact_threshold_zeros_and_gaps(self):
        rows = [row(1, 6), row(11), row(12, 3)]
        for kg, warn in [
            ("0", False),
            ("0.6", True),
            ("0.600000000001", False),
            ("14.999999999999", False),
            ("15", True),
        ]:
            sheet, _, _ = harvest_plan(rows)
            sheet["tasks"][0]["decision"] = decision(kg)
            a, b = compare_reports(rows, M, day_review=sheet)["results"]
            self.assertEqual((a["elapsed_days"], a["unrecorded_days"]), (10, 9))
            self.assertIn("calendar_gap", a["limits"])
            self.assertNotIn("recheck_total_scale", a["limits"])
            self.assertEqual((b["elapsed_days"], b["unrecorded_days"]), (1, 0))
            self.assertNotIn("calendar_gap", b["limits"])
            self.assertEqual("recheck_total_scale" in b["limits"], warn)

    def test_gap_survives_hold_and_leap_day(self):
        result = compare_reports(
            [dict(row(1, 1), day="2024-02-28"), dict(row(2), day="2024-03-01")], M
        )["results"][0]
        self.assertEqual((result["status"], result["elapsed_days"]), ("hold", 2))
        self.assertIn("calendar_gap", result["limits"])

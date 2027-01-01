# SPDX-License-Identifier: MIT
"""Check both planners against choices enumerated without their recurrence."""

import json
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from cetra_kernel.farm import TableError
from test_day_checks import M, compare_reports, decision, harvest_plan, row


class Quality(unittest.TestCase):
    def test_near_day_and_immediate_answer(self):
        rows = [
            dict(row(i, n), group=g, day=at)
            for i, (g, at, n) in enumerate(
                [
                    ("A", "2026-01-01", 2),
                    ("A", "2026-06-04", None),
                    ("B", "2026-06-03", 2),
                    ("B", "2026-06-04", None),
                ],
                1,
            )
        ]
        sheet, stats, _ = harvest_plan(rows, budget=1)
        self.assertEqual(stats["additional_with_budget"], 1)
        self.assertEqual(sheet["tasks"][0]["group"], "B")
        sheet, _, _ = harvest_plan([row(1), row(2), row(3, 7)], budget=2)
        self.assertEqual([t["day"][-2:] for t in sheet["tasks"]], ["02", "01"])

    def test_cycle(self):
        for changed in ("C2", "", None):
            rows = [dict(row(1, 6), 作期="C1"), dict(row(2), 作期=changed)]
            result = compare_reports(rows, M)["results"][0]
            self.assertIn("cycle_changed", result["reasons"])
            self.assertEqual(harvest_plan(rows)[0]["tasks"], [])
        rows = [dict(row(1, 6), cycle="C1"), dict(row(2), cycle="C1")]
        self.assertEqual(harvest_plan(rows)[1]["additional_with_budget"], 1)

    def test_acknowledgement_is_history_not_suppression(self):
        rows = [row(1, 6), row(2), row(3, 7)]
        for kg, ack in [
            (
                "55",
                {
                    "code": "recheck_total_scale",
                    "reference": "2026-04-01",
                    "reference_kg": "6",
                },
            ),
            ("0", {"code": "recheck_zero_work"}),
        ]:
            sheet, _, _ = harvest_plan(rows)
            task = sheet["tasks"][0]
            task["decision"] = dict(decision(kg), warning_ack=dict(ack, kg=kg))
            first, second = compare_reports(rows, M, day_review=sheet)["results"]
            for r in (first, second):
                self.assertIn(ack["code"], r["limits"])
                self.assertEqual(
                    r["basis"]["day_checks"][0]["decision"], task["decision"]
                )
            for invalid in (None, dict(ack, kg="4"), dict(ack, code="fake", kg=kg)):
                task["decision"]["warning_ack"] = invalid
                with self.assertRaises(TableError):
                    harvest_plan(rows, day_review=sheet)
        sheet["schema"] = "cetra.harvest-day/1"
        task["decision"] = decision("55")
        a, b = compare_reports(rows, M, day_review=sheet)["results"]
        self.assertEqual((a["value"], b["value"]), ("49", "-48"))
        self.assertIn("recheck_total_scale", a["limits"])
        self.assertNotIn("warning_ack", a["basis"]["day_checks"][0]["decision"])

    def test_no_work_or_no_positive_reference(self):
        for role in ("independent", "unreported"):
            rows = [row(1, 6), dict(row(2), role=role)]
            sheet, _, _ = harvest_plan(rows)
            sheet["tasks"][0]["decision"] = decision("0")
            (r,) = compare_reports(rows, M, day_review=sheet)["results"]
            self.assertNotIn("recheck_zero_work", r["limits"])
            self.assertNotIn("recheck_total_scale", r["limits"])

    def test_mixed_intervals(self):
        randomizer = random.Random(315)
        inputs, expected = [], []
        with tempfile.TemporaryDirectory() as directory:
            for scenario in range(160):
                rows = []
                for group in ("A", "B"):
                    day = date(2026, 1, 1)
                    for i in range(4):
                        day += timedelta(days=randomizer.choice([1, 2, 4, 90]))
                        rows.append(
                            dict(
                                row(i, randomizer.choice([None, None, 1])),
                                group=group,
                                id=group + str(i),
                                day=day.isoformat(),
                            )
                        )
                budget = randomizer.randint(1, 4)
                sheet, _, _ = harvest_plan(rows)
                statuses = {
                    (r["group"], r["day"]): "known" if r["value"] else "open"
                    for r in rows
                }
                for t in sheet["tasks"]:
                    if randomizer.random() < 0.25:
                        t["decision"] = decision(randomizer.choice([None, "4"]))
                        statuses[t["group"], t["day"]] = t["decision"]["kind"]
                left = max(
                    0,
                    budget - sum(s in ("unknown", "total") for s in statuses.values()),
                )
                known = {k for k, v in statuses.items() if v in ("known", "total")}
                candidates = sorted(k for k, v in statuses.items() if v == "open")
                pairs = [
                    (a, b) for a, b in zip(statuses, list(statuses)[1:]) if a[0] == b[0]
                ]

                def score(picks, known=known, pairs=pairs):
                    reached = known.union(picks)
                    days = [
                        (date.fromisoformat(b[1]) - date.fromisoformat(a[1])).days
                        for a, b in pairs
                        if {a, b} <= reached
                    ]
                    return -len(days), sum(days), len(picks), picks

                best = min(
                    score(picks)
                    for size in range(left + 1)
                    for picks in combinations(candidates, size)
                )
                html = Path(directory) / f"review{scenario}.html"
                form, stats, edges = harvest_plan(
                    rows[::-1], budget=budget, day_review=sheet, field_sheet=html
                )
                labels = [(t["group"], t["day"]) for t in form["tasks"]]
                self.assertEqual(
                    tuple(sorted(labels[: stats["recommended_days"]])), best[3]
                )
                self.assertEqual(
                    stats["answers_now"] + stats["additional_with_budget"], -best[0]
                )
                payload = json.loads(
                    html.read_text()
                    .split('id="records">', 1)[1]
                    .split("</script>", 1)[0]
                )
                inputs.append(
                    [form["tasks"], edges, payload["order"], budget, payload["spans"]]
                )
                expected.append(
                    [
                        list(range(stats["recommended_days"])),
                        stats["additional_with_budget"],
                    ]
                )
        if shutil.which("node"):
            script = (ROOT / "cetra_kernel/farm/field.html").read_text()
            runner = (
                script[script.index("function planDays(") : script.index("let plan\n")]
                + """
const inputs=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
console.log(JSON.stringify(inputs.map(input=>{const p=planDays(...input);return [[...p.picks],p.additional]})))
"""
            )
            raw = subprocess.check_output(
                ["node", "-e", runner], input=json.dumps(inputs), text=True
            )
            self.assertEqual(json.loads(raw), expected)

    @unittest.skipUnless(
        shutil.which("node"), "Node is optional for local Python tests"
    )
    def test_offline_decimal_and_ack(self):
        page = (ROOT / "cetra_kernel/farm/field.html").read_text()

        def section(start, end):
            return page[page.index(start) : page.index(end, page.index(start))]

        runner = (
            section("function scaled(", "function showChanges(")
            + section("function warning(", "function scaleNotice(")
            + section("function validAck(", "function draw(")
            + """
const tasks=[],index=0,context=[{peers:[{day:"2026-04-01",kg:"6",elapsed:1}]}]
const t={day:"2026-04-02",subtotal:"0",lines:[{role:"work"}]}
const results=["55","0","5.5","1.2","30"].map(kg=>{
 const ack=warning(t,kg)
 if(ack&&!validAck({kg,warning_ack:ack},t))throw Error()
 return ack?.code||null
})
context[0].peers[0].elapsed=10
results.push(warning(t,"55")||null)
console.log(JSON.stringify([results,delta("5.100000000001","6.2"),delta("10","4.75"),delta("0","0.00")]))
"""
        )
        warnings, positive, negative, zero = json.loads(
            subprocess.check_output(["node", "-e", runner], text=True)
        )
        scale = "recheck_total_scale"
        self.assertEqual(
            warnings, [scale, "recheck_zero_work", None, scale, scale, None]
        )
        self.assertEqual((positive, negative, zero), ("+1.099999999999", "-5.25", "0"))

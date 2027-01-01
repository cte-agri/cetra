# SPDX-License-Identifier: MIT
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from cetra_kernel import as_result, decide
from cetra_kernel.farm import compare
from test_day_checks import M, compare_reports, row


class ReadModel(unittest.TestCase):
    def test_exact_and_direction(self):
        kernel = decide(
            json.loads((ROOT / "examples/direction-request.json").read_text())
        )
        farm = compare(
            [
                {"group": "A", "at": "2026-01-0" + str(i), "value": n, "plants": 3}
                for i, n in enumerate([1, 2], 1)
            ],
            "greenhouse_vegetables",
            "visible_fruit",
        )[0]
        report = compare_reports([row(1, 6), row(2, "5.5")], M)["results"][0]
        a, b, c = map(as_result, (kernel, farm, report))
        self.assertEqual(set(a), set(b))
        self.assertEqual(set(a), set(c))
        self.assertEqual(
            (a["value"], a["unit"], a["possible_delta"]["max"]),
            ("decreased", None, "-17"),
        )
        self.assertEqual(
            (b["status"], b["value"], b["unit"]), ("conditional", "1/3", "fruit/plant")
        )
        self.assertTrue(b["assumed"])
        self.assertEqual(
            (c["value"], c["unit"], c["evidence"]), ("-1/2", "kg", ["1@1", "2@1"])
        )
        c["basis"].clear()
        self.assertTrue(report["basis"])
        with self.assertRaises(ValueError):
            as_result(dict(report, status="future"))

    def test_holds(self):
        records = [
            decide({}),
            compare(
                [{"group": "B", "at": "2026-01-01", "value": 1}],
                "greenhouse_vegetables",
                "visible_fruit",
            )[0],
            compare_reports([row(1, 3), row(2)], M)["results"][0],
        ]
        for r in records:
            view = as_result(r)
            self.assertEqual(view["source_status"], r["status"])
            self.assertEqual((view["status"], view["value"]), ("hold", None))
            self.assertTrue(view["checks"])

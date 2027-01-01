# SPDX-License-Identifier: MIT
import csv
import sys
import unittest
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cetra_kernel.farm import TableError, compare, compare_history, definition


class FarmTimePrecision(unittest.TestCase):
    def camera(self, first, *others, midnight_is_exact=False):
        with (ROOT / "examples/camera.csv").open(encoding="utf-8") as source:
            template = next(csv.DictReader(source))
        rows = [
            {**template, "日付": stamp, "調査番号": f"S{i}", "検出数": 24 + 2 * i}
            for i, stamp in enumerate((first, *others))
        ]
        opts = {
            "midnight_is_exact": midnight_is_exact,
            "profile": ROOT / "examples/camera-profile.json",
        }
        result = compare(rows, "greenhouse_vegetables", "visible_fruit", **opts)
        self.assertEqual(
            result,
            compare(rows[::-1], "greenhouse_vegetables", "visible_fruit", **opts),
        )
        return result[0]

    def test_unknown_hour(self):
        for stamp in ("2026-12-07", "２０２６年１２月７日", date(2026, 12, 7)):
            r = self.camera(stamp, "2026-12-07 09:00")
            self.assertEqual(r["status"], "hold")
            self.assertIsNone(r["value"])
            self.assertIn({"code": "order_unknown", "field": "at"}, r["reasons"])

    def test_explicit_clocks(self):
        for first in (
            datetime.combine(date(2026, 12, 7), datetime.min.time()),
            "2026-12-07 00:00",
            "2026/12/7 0:00",
        ):
            self.assertIsNone(self.camera(first, "2026-12-07 09:00")["value"])
            self.assertEqual(
                self.camera(first, "2026-12-07 09:00", midnight_is_exact=True)["value"],
                1,
            )
        self.assertEqual(
            self.camera("2026-12-07 08:00", "2026-12-07 09:00")["value"], 1
        )
        self.assertIsNone(
            self.camera("2026-12-07", "2026-12-07 09:00", midnight_is_exact=True)[
                "value"
            ]
        )
        early = self.camera(
            "2026-12-07 00:00", "2026-12-07 09:00", midnight_is_exact=True
        )
        self.assertEqual(early["from"], "2026-12-07 00:00:00")
        late = self.camera("2026-12-07 15:00", "2026-12-07 09:00")
        self.assertEqual(late["value"], -1)

    def test_day_boundary(self):
        self.assertEqual(self.camera("2026-12-07", "2026-12-08 00:00")["value"], 1)
        self.assertEqual(self.camera("2026-12-07", "2026-12-08")["value"], 1)
        late = datetime.combine(date(2026, 12, 7), datetime.max.time())
        r = self.camera("2026-12-07", "2026-12-07 09:00", late)
        self.assertEqual(r["status"], "hold")
        self.assertTrue(r["to"].endswith("23:59:59.999999"))

    def test_year_allowed_only_for_annual_observations(self):
        with self.assertRaises(TableError):
            self.camera("2026年産", "2026-12-07")
        rows = definition("paddy")["example"]
        rows[0]["at"], rows[1]["at"] = "2025年産", "2026年産"
        result = compare(rows, "paddy")[0]
        self.assertEqual(result["status"], "answered")
        self.assertEqual((result["from"], result["to"]), ("2025", "2026"))
        rows[1]["at"] = "2025-10-02"
        self.assertEqual(compare(rows, "paddy")[0]["status"], "hold")

    def milk(self, observed, end):
        row = definition("dairy")["example"][0]
        self.assertEqual(row["end"], "2026-06-08")
        entry = {
            "id": "m",
            "revision": 1,
            "observed_at": observed,
            "recorded_at": observed,
            "row": row,
        }
        return compare_history(
            [entry],
            "dairy",
            "milk",
            observed_until=observed,
            known_at=observed,
            period_end=end,
        )

    def test_inclusive_requires_next_local_midnight(self):
        for clock in ("01:00:00", "23:59:59"):
            with self.assertRaisesRegex(TableError, "later than"):
                self.milk(f"2026-06-08T{clock}+09:00", "inclusive")
        self.milk("2026-06-09T00:00:00+09:00", "inclusive")

    def test_exclusive_still_accepts_end_boundary(self):
        self.milk("2026-06-08T00:00:00+09:00", "exclusive")

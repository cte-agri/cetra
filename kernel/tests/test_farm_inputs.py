# SPDX-License-Identifier: MIT
"""Spreadsheet, history and method-policy entry points must agree."""

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from cetra_kernel.farm import TableError, audit, compare, compare_history, definition

FARM = ("greenhouse_vegetables", "visible_fruit")
ORCHARD = ("orchard", "fruit_on_tree")


class InputPolicy(unittest.TestCase):
    def setUp(self):
        a, b = definition(*FARM)["example"]
        self.rows = [
            dict(a, at="2026/12/7 0:00", value=24, plants=2),
            dict(b, at="2026-12-07 09:00", value=26, plants=2),
        ]

    def test_precision_override(self):
        a, b = self.rows
        self.assertEqual(
            compare([dict(a, 時刻精度="instant"), b], *FARM)[0]["value"], 1
        )
        self.assertIsNone(
            compare([dict(a, time_precision="day"), b], *FARM, midnight_is_exact=True)[
                0
            ]["value"]
        )
        for row in (
            dict(a, time_precision="guess"),
            dict(a, at="2026-12-07", time_precision="instant"),
            dict(a, at="2026-12-07 08:00", time_precision="day"),
        ):
            with self.assertRaises(TableError):
                compare([row, b], *FARM)
        with self.assertRaises(TableError):
            compare(self.rows, *FARM, midnight_is_exact="false")

    def test_csv_cli_audit_and_history(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "times.csv"
            with p.open("w", newline="") as file:
                w = csv.DictWriter(file, fieldnames=list(self.rows[0]))
                w.writeheader()
                w.writerows(self.rows)
            time = "2026-12-07T16:00:00+09:00"
            events = [
                {
                    "id": str(i),
                    "row": r,
                    "revision": 1,
                    "observed_at": time,
                    "recorded_at": time,
                }
                for i, r in enumerate(self.rows)
            ]
            for exact in (False, True):
                opts = {"midnight_is_exact": exact}
                self.assertEqual(audit(p, *FARM, **opts)["ready"], exact)
                expected = compare(self.rows, *FARM, **opts)
                self.assertEqual(
                    compare_history(
                        events, *FARM, known_at=time, observed_until=time, **opts
                    )["results"],
                    expected,
                )
                command = [
                    sys.executable,
                    "-m",
                    "cetra_kernel.farm",
                    str(p),
                    "--farm",
                    FARM[0],
                    "--metric",
                    FARM[1],
                    "--json",
                ]
                proc = subprocess.run(
                    command + (["--midnight-is-exact"] if exact else []),
                    cwd=ROOT,
                    check=False,
                    text=True,
                    capture_output=True,
                )
                self.assertEqual(proc.returncode, int(not exact), proc.stderr)
                self.assertEqual(json.loads(proc.stdout), expected)

    def test_registered_and_unregistered_methods(self):
        for farm in (FARM, ORCHARD):
            for method in (
                "camera",
                "画像解析",
                "AIカメラ",
                "カメラ計測",
                "ドローン",
                "ｶﾒﾗ",
                "ＣＡＭＥＲＡ",
                "vision",
                "センサー",
                "RGB",
                "UAV",
                "撮像",
            ):
                rows = [
                    dict(r, method=method, 撮影面=v, detector=v, confidence="0.4")
                    for r, v in zip(definition(*farm)["example"], ["front", "back"])
                ]
                (strict,) = compare(rows, *farm, strict=True)
                self.assertIsNone(strict["value"], method)
                self.assertIsNone(strict["reported"])
                self.assertEqual(strict["status"], "hold")
                self.assertIn("撮影面", strict["unused_columns"])
                self.assertEqual(compare(rows, *farm)[0]["status"], "conditional")
            (manual,) = compare(
                [dict(r, method="目視") for r in rows], *farm, strict=True
            )
            self.assertEqual(manual["conditions_unchecked"], [])
            self.assertEqual(manual["status"], "answered")

    def test_orchard_profile(self):
        rows = [
            dict(
                r,
                method="画像解析",
                view="front",
                detector="d1",
                confidence="0.98",
                members="a|b|c|d",
                identity="stable",
                tracker="track@1",
            )
            for r in definition(*ORCHARD)["example"]
        ]

        def run(**changed):
            return compare(
                [rows[0], dict(rows[1], **changed)],
                *ORCHARD,
                profile="orchard_camera@1",
            )[0]

        self.assertEqual(run()["value"], 10)
        for changed in (
            {"view": "back"},
            {"detector": "d2"},
            {"confidence": "0.4"},
            {"identity": "round_local"},
            {"method": "mystery"},
        ):
            self.assertIsNone(run(**changed)["value"])
        with self.assertRaises(TableError):
            compare(rows, *ORCHARD, profile="greenhouse_camera@1")

    def test_calendar_gap(self):
        rows = [
            dict(row, at=day)
            for row, day in zip(self.rows, ["2026-01-01", "2026-03-26"])
        ]
        (r,) = compare(rows, *FARM)
        self.assertEqual((r["elapsed_days"], r["unrecorded_days"]), (84, 83))
        self.assertIn("calendar_gap", r["limits"])

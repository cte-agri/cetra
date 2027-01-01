# SPDX-License-Identifier: MIT
import csv
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cetra_kernel.farm import TableError, audit, compare, explain

FARM = ("greenhouse_vegetables", "visible_fruit")
CAMERA = "greenhouse_camera@1"
COLUMNS = {"group": "栽培区", "value": "検出数"}


class Camera(unittest.TestCase):
    def setUp(self):
        with (ROOT / "examples/camera.csv").open(encoding="utf-8") as f:
            self.rows = list(csv.DictReader(f))[:2]

    def test_packaged_profile_and_aliases(self):
        (result,) = compare(self.rows, *FARM, profile=CAMERA)
        self.assertEqual(
            [result],
            compare(self.rows, *FARM, profile=ROOT / "examples/camera-profile.json"),
        )
        self.assertEqual(result["value"], 1)
        self.assertEqual(result["profile"], CAMERA)
        self.assertEqual(
            set(result["conditions_checked"]),
            {
                "plant_identity",
                "camera_view",
                "detector_version",
                "tracking_confidence",
            },
        )
        self.assertEqual(
            set(result["conditions_unchecked"]),
            {"camera_calibration", "occlusion_rate"},
        )
        self.assertTrue(audit(self.rows, *FARM, profile=CAMERA)["ready"])
        self.assertNotIn("P1", json.dumps(result))

    def test_strict_camera_needs_policy(self):
        for method in ("camera", "Camera", "カメラ", "画像"):
            rows = [dict(r, 数え方=method) for r in self.rows]
            (result,) = compare(rows, *FARM, columns=COLUMNS, strict=True)
            self.assertIn(
                {"field": "method", "code": "camera_profile_required"},
                result["reasons"],
            )
            self.assertIsNone(result["value"])
            self.assertIsNone(result["reported"])
            self.assertEqual(result["conditions_checked"], [])
            self.assertIn(CAMERA, explain(result, "ja"))
            (result,) = compare(rows, *FARM, columns=COLUMNS)
            self.assertEqual(result["status"], "conditional")
            self.assertIn("camera_conditions_unverified", result["limits"])
            self.assertIn("camera_view", result["conditions_unchecked"])

    def test_strict_visual_still_answers(self):
        rows = [dict(r, 数え方="visual") for r in self.rows]
        (result,) = compare(rows, *FARM, columns=COLUMNS, strict=True)
        self.assertEqual((result["status"], result["value"]), ("answered", 1))
        self.assertEqual(result["conditions_checked"], [])

    def test_conditions_run_even_if_mismatch(self):
        for field, value, condition in [
            ("撮影面", "back", "camera_view"),
            ("検出版", "v2", "detector_version"),
            ("対応信頼度", "0.84", "tracking_confidence"),
            ("個体ID一覧", "X|Y", "plant_identity"),
        ]:
            rows = [self.rows[0], {**self.rows[1], field: value}]
            (result,) = compare(rows, *FARM, profile=CAMERA)
            self.assertIn(condition, result["conditions_checked"])
            self.assertEqual(result["status"], "hold")
            self.assertIsNone(result["value"])

    def test_no_check_claimed_without_evidence(self):
        self.rows[0]["対応信頼度"] = ""
        (r,) = compare(self.rows, *FARM, profile=CAMERA)
        self.assertEqual(r["status"], "hold")
        self.assertIn("tracking_confidence", r["conditions_unchecked"])
        self.rows[0]["日付"] = self.rows[1]["日付"]
        (r,) = compare(self.rows, *FARM, profile=CAMERA)
        self.assertEqual(r["conditions_checked"], [])

    def test_no_policy_downgrade(self):
        cfg = json.loads((ROOT / "examples/camera-profile.json").read_text())
        cfg["tracking"]["min_confidence"] = "0.50"
        self.assertRaises(TableError, compare, self.rows, *FARM, profile=cfg)

    def test_same_day_sort_and_replay(self):
        rows = [self.rows[0], dict(self.rows[1], 日付="2026-12-07 00:00")]
        for r in rows:
            del r["調査番号"]
        (result,) = compare(rows, *FARM, profile=CAMERA)
        self.assertEqual(
            [result], compare([rows[1], rows[0], rows[0]], *FARM, profile=CAMERA)
        )
        self.assertEqual(result["reasons"][0]["code"], "several_records")
        (explicit,) = compare(rows, *FARM, profile=CAMERA, midnight_is_exact=True)
        self.assertEqual(
            explicit["reasons"], [{"code": "order_unknown", "field": "at"}]
        )

"""Black-box migration checks. Synthetic records only."""

# SPDX-License-Identifier: MIT
import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Migration(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.file = Path(sandbox.name) / "observations.csv"
        with (ROOT / "observations.csv").open(encoding="utf-8") as stream:
            self.rows = list(csv.DictReader(stream))

    def call(self, rows, *args, status=0):
        with self.file.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        before = self.file.read_bytes()
        result = subprocess.run(
            [sys.executable, "audit.py", self.file, *args],
            cwd=ROOT,
            capture_output=True,
            check=False,
        )
        self.assertEqual(before, self.file.read_bytes())
        self.assertEqual(result.returncode, status, result)
        return json.loads(result.stdout)

    def test_coverage(self):
        a, b = self.rows
        no_count = [dict(a, plot="other"), dict(b, plot="other", fruit_count="")]
        records = self.rows + no_count + [a]
        report = self.call(records, status=1)
        self.assertEqual(report, self.call(records[::-1], status=1))
        self.assertEqual(report["input_rows"], 5)
        self.assertEqual(report["plots"], 2)
        self.assertEqual(report["answered"], 1)
        self.assertEqual(report["held"], 1)
        self.assertEqual(report["rows_missing"], {"members": 5, "fruit_count": 1})
        self.assertEqual(
            report["by_reason"], {"comparable": 1, "observation_missing": 1}
        )
        self.assertNotIn("tomato-a", json.dumps(report))
        self.assertEqual(report["answered_membership"], {"plant_set_and_count": 1})
        self.assertEqual(self.call(records, "--plot", "tomato-a")["answered"], 1)

    def test_missing_fields(self):
        for row in self.rows:
            del row["survey_id"]
        summary = self.call(self.rows, status=1)
        self.assertEqual(summary["by_reason"], {"survey_missing": 1})
        self.assertEqual(summary["rows_missing"]["survey_id"], 2)
        for row in self.rows:
            del row["method_version"]
        summary = self.call(self.rows, status=2)
        self.assertEqual(summary["rows_missing"]["method_version"], 2)
        self.assertEqual(summary["rows_missing"]["survey_id"], 2)
        self.assertEqual(summary["held"], 1)

    def test_malformed_row_never_falls_back(self):
        a, b = self.rows
        bad = dict(a, id="bad", at="omitted", method_version="")
        summary = self.call(
            [a, b, bad, dict(a, plot="other"), dict(b, plot="other")],
            "--details",
            status=2,
        )
        self.assertEqual(summary["by_reason"], {"comparable": 1, "invalid_csv": 1})
        self.assertEqual(summary["rows_invalid"], {"at": 1, "method_version": 1})
        self.assertEqual([e["line"] for e in summary["details"][1]["errors"]], [4, 4])
        self.assertNotIn("omitted", json.dumps(summary))

    def test_selected_series_and_correction(self):
        a, b = self.rows
        records = [a, b, dict(a, id="X", plant_set="set-2")]
        self.assertEqual(
            self.call(records, status=1)["by_status"], {"selection_required": 1}
        )
        self.assertEqual(self.call(records, "--plant-set", "set-1")["answered"], 1)
        records.append(
            dict(a, id="X", revision="2", survey_id="S-21", at="2026-12-21T10:00:00Z")
        )
        self.assertEqual(self.call(records)["answered"], 1)

    def test_alias_members_and_overlap(self):
        for row in self.rows:
            row["調査"] = row.pop("survey_id")
            row["members"] = json.dumps([str(i) for i in range(10)])
        args = ("--map", "survey_id=調査")
        summary = self.call(self.rows, *args)
        self.assertEqual(summary["answered_membership"], {"member_ids": 1})
        self.rows.append(dict(self.rows[0], id="X", at="2026-12-15T10:00:00Z"))
        self.assertEqual(
            self.call(self.rows, *args, status=1)["by_reason"],
            {"survey_order_uncertain": 1},
        )
        self.assertEqual(
            self.call(self.rows, "--map", "id=plot", status=2)["error"]["code"],
            "missing_or_reused_column",
        )

    def test_unknown_plot_and_empty_file(self):
        self.assertEqual(
            self.call(self.rows, "--plot", "unknown", status=2)["error"]["code"],
            "plot_not_found",
        )
        self.assertEqual(
            self.call([dict(self.rows[0], plot="")], status=2)["error"]["column"],
            "plot",
        )
        self.assertEqual(
            self.call([dict(self.rows[0], plot="a")], status=1)["by_reason"],
            {"insufficient_history": 1},
        )


if __name__ == "__main__":
    unittest.main()

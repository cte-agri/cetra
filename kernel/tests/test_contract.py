import itertools
import json
import random
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cetra_kernel as kernel

E = ROOT / "examples"
VECTORS = json.loads((ROOT / "cases.json").read_text())["examples"]
WINDOW = {"start": "2026-06-01T00:00:00+09:00", "end": "2026-06-01T04:00:00+09:00"}


def sample(name):
    path = E / name
    profile = path.with_suffix(".map.json")
    return kernel.read(path, profile if profile.exists() else None)


class Examples(unittest.TestCase):
    def test_vectors(self):
        checks = 0
        for case in VECTORS:
            for test in case["tests"]:
                baseline = None
                for order in itertools.permutations(case["observations"]):
                    for rows in (list(order), list(order) * 2):
                        before = deepcopy(rows)
                        result = kernel.evaluate(
                            rows,
                            test["question"],
                            window=test.get("window"),
                            profiles=case.get("profiles"),
                        )
                        self.assertEqual(before, rows)
                        self.assertEqual(
                            {k: result[k] for k in test["expect"]},
                            test["expect"],
                            case["name"],
                        )
                        if baseline is not None:
                            self.assertEqual(result, baseline)
                        baseline = result
                        checks += 1
        self.assertEqual(checks, 236)

    def test_cross_format(self):
        a, b = map(sample, ["weekly.csv", "service.json"])
        self.assertEqual(a[0]["origin"]["value"], "source:平均茎径")
        self.assertEqual(a[0]["origin"]["statistic"], "declared")
        self.assertNotIn("survey", a[0])
        self.assertNotEqual(a[0]["ref"], b[0]["ref"])
        for q in kernel.QUESTIONS:
            results = [kernel.evaluate(rows, q) for rows in [a, b]]
            self.assertNotEqual(results[0]["evidence"], results[1]["evidence"])
            for key in ["status", "value", "unit", "reason", "limits"]:
                self.assertEqual(results[0][key], results[1][key])
        self.assertEqual(kernel.evaluate(b, "reported_delta")["value"], "1.0")
        self.assertIsNone(kernel.evaluate(a, "sample_mean_delta")["value"])

    def test_replacement(self):
        rows = sample("replacement.json")
        self.assertEqual(
            [r["value"] for r in kernel.inspect(rows)], ["16", "1.6", None, "-9", None]
        )
        common = kernel.evaluate(rows, "common_total_delta")
        self.assertEqual(common["basis"]["common_count"], 9)
        self.assertEqual(common["basis"]["excluded"], [["J"], ["K"]])
        self.assertEqual(
            kernel.evaluate(rows, "baseline_total_delta")["reason"],
            "baseline_members_missing",
        )

    def test_frequency(self):
        rows = sample("frequency.json")
        a = kernel.evaluate(rows, "measurement_mean_delta")
        b = kernel.evaluate(rows, "sample_mean_delta")
        self.assertEqual(a["value"], "-2.2")
        self.assertIn("unequal_sampling_frequency", a["limits"])
        self.assertEqual(b["value"], "1.0")
        self.assertNotEqual(a["basis"]["weighting"], b["basis"]["weighting"])
        self.assertIsNone(kernel.evaluate(rows, "reported_delta")["value"])

    def test_bounds_and_missing_ids(self):
        rows = sample("known_members_missing_breakdown.json")
        out = kernel.evaluate(rows, "baseline_total_delta")
        self.assertIsNone(out["value"])
        self.assertEqual(
            out["basis"]["possible_delta"],
            {"min": "-112", "max": "16", "unit": "fruit"},
        )
        del rows[1]["sample"]["members"]
        out = kernel.evaluate(rows, "baseline_total_delta")
        self.assertNotIn("possible_delta", out["basis"])
        self.assertEqual(out["reason"], "membership_missing")

    def test_details_and_zero(self):
        rows = sample("counts.csv")
        for n in range(129):
            rows[2]["value"] = str(n)
            out = kernel.evaluate(rows, "baseline_total_delta")
            self.assertEqual(out["value"], str(16 - n))
            self.assertEqual(len(out["evidence"]), 3)
            self.assertEqual(kernel.evaluate(rows, "reported_delta")["value"], "16")
        rows[2]["value"] = "129"
        self.assertEqual(
            kernel.evaluate(rows, "baseline_total_delta")["reason"],
            "component_total_conflict",
        )

    def test_malformed_part(self):
        rows = sample("counts.csv")
        for field, bad in [
            ("survey", "other"),
            ("method", "other"),
            ("part_of", "void"),
        ]:
            mutated = deepcopy(rows)
            mutated[-1][field] = bad
            self.assertIsNone(kernel.evaluate(mutated, "baseline_total_delta")["value"])
        rows.append(dict(rows[-1], ref="another/part@1"))
        self.assertEqual(
            kernel.evaluate(rows, "baseline_total_delta")["reason"], "component_overlap"
        )

    def test_survey_and_method(self):
        rows = sample("replacement.json")
        rows[1]["method"] = "vision@2"
        self.assertEqual(kernel.evaluate(rows, "reported_delta")["value"], "16")
        self.assertIn(
            "method_changed", kernel.evaluate(rows, "reported_delta")["limits"]
        )
        self.assertEqual(
            kernel.evaluate(rows, "common_total_delta")["status"], "review_required"
        )
        del rows[1]["method"]
        del rows[1]["survey"]
        out = kernel.evaluate(rows, "common_total_delta")
        self.assertTrue({"method", "survey"} <= {c["field"] for c in out["checks"]})

    def test_null_is_not_zero(self):
        rows = sample("weekly.csv")
        rows[-1].update(value=None, missing_reason="not_read")
        self.assertEqual(
            kernel.evaluate(rows, "reported_delta")["reason"], "measurement_missing"
        )
        rows[-1].pop("missing_reason")
        rows[-1]["value"] = "0"
        self.assertEqual(kernel.evaluate(rows, "reported_delta")["value"], "-10.0")

    def test_reference_idempotence(self):
        rows = sample("counts.csv")
        dup = deepcopy(rows[0])
        dup["sample"]["members"].reverse()
        self.assertEqual(kernel.inspect(rows + [dup]), kernel.inspect(rows))
        dup["value"] = "0"
        self.assertEqual(
            kernel.evaluate([dup] + rows, "reported_delta")["reason"],
            "reference_conflict",
        )

    def test_multiple_rows(self):
        rows = sample("weekly.csv")
        pair = [r["ref"] for r in rows]
        rows.append(dict(rows[0], ref="extra"))
        self.assertEqual(
            kernel.evaluate(rows, "reported_delta")["status"], "selection_required"
        )
        self.assertEqual(
            kernel.evaluate(rows, "reported_delta", pair=pair)["value"], "1.0"
        )
        self.assertEqual(
            kernel.evaluate(rows, "reported_delta", pair=["missing", "extra"])[
                "reason"
            ],
            "pair_not_found",
        )

    def test_interval_and_timezones(self):
        rows = sample("unequal_duration.json")
        rows[0]["time"]["end"] = "2026-05-31T16:00:00Z"
        self.assertEqual(
            kernel.evaluate(rows, "time_mean", window=WINDOW)["value"], "23"
        )
        rows[0]["time"]["end"] = "2026-05-31T16:00:00.000001Z"
        self.assertEqual(
            kernel.evaluate(rows, "time_mean", window=WINDOW)["reason"],
            "interval_overlap",
        )
        rows[0]["time"]["end"] = "2026-05-31T16:00:00"
        self.assertEqual(
            kernel.evaluate(rows, "time_mean", window=WINDOW)["status"], "invalid_input"
        )

    def test_rounded_and_negative(self):
        rows = sample("weekly.csv")
        for value, display in [
            ("10.005", "0.01"),
            ("9.995", "-0.01"),
            ("9.999", "0.0"),
        ]:
            rows[1]["value"] = value
            ans = kernel.evaluate(rows, "reported_delta")
            self.assertEqual(ans["value"], display)
        self.assertIn("nonzero_before_rounding", ans["limits"])
        self.assertEqual(ans["basis"]["exact"], "-1/1000")

    def test_bad_structures(self):
        rows = sample("counts.csv")
        for bad in [None, [], True, {}, 0, "", " ", [{}]]:
            for field in (
                "metric",
                "scope",
                "unit",
                "sample",
                "time",
                "value",
                "statistic",
                "survey",
                "method",
            ):
                r = kernel.evaluate(
                    [dict(rows[0], **{field: bad}), *rows[1:]], "baseline_total_delta"
                )
                if field == "value" and type(bad) is int and bad == 0:
                    self.assertEqual(r["value"], "98")
                else:
                    self.assertIsNone(r["value"], (field, bad))

    def test_random_order_and_replay(self):
        rng = random.Random(3001)
        template = sample("counts.csv")
        for _ in range(250):
            rows = deepcopy(template)
            rows[-1]["value"] = str(rng.randrange(129))
            rows[0]["value"] = str(rng.randrange(300))
            expected = kernel.inspect(rows)
            rows += rng.choices(rows, k=5)
            rng.shuffle(rows)
            self.assertEqual(expected, kernel.inspect(rows))


class Readers(unittest.TestCase):
    def test_strict_input(self):
        with tempfile.TemporaryDirectory() as base:
            p = Path(base) / "sample.csv"
            m = E / "weekly.map.json"
            for content in ["x,x\n1,2", "x\n1,2", "x\n1", 'x\n"a']:
                p.write_text(content)
                with self.assertRaises(kernel.InputError):
                    kernel.read(p, m)
            p.write_text((E / "weekly.csv").read_text(), encoding="utf-8-sig")
            self.assertEqual(kernel.read(p, m), sample("weekly.csv"))
            q = Path(base) / "test.json"
            for content in ['{"x":1,"x":2}', "[NaN]", '{"bad":1}', "[]..."]:
                q.write_text(content)
                with self.assertRaises(kernel.InputError):
                    kernel.read(q)

    def test_source_cannot_be_overwritten(self):
        m = json.loads((E / "weekly.map.json").read_text())
        m["constants"]["value"] = "0"
        with self.assertRaises(kernel.InputError):
            kernel.read(E / "weekly.csv", m)

    def test_cli_privacy(self):
        cmd = [
            sys.executable,
            "-m",
            "cetra_kernel",
            "evaluate",
            "examples/counts.csv",
            "common_total_delta",
            "--map",
            "examples/counts.map.json",
        ]
        result = subprocess.check_output(cmd, cwd=ROOT, text=True)
        self.assertNotIn("plotA", result)
        self.assertEqual(json.loads(result)["value"], "-14")
        self.assertIn(
            "plotA", subprocess.check_output(cmd + ["--details"], cwd=ROOT, text=True)
        )


class Evidence(unittest.TestCase):
    def test_feature_removal(self):
        rows = sample("counts.csv")
        self.assertEqual(kernel.evaluate(rows, "baseline_total_delta")["value"], "-14")
        for key in [
            "survey",
            "method",
            "scope",
            "sample.members",
            "sample.complete",
            "time",
        ]:
            for i in range(2):
                smaller = deepcopy(rows)
                dest = smaller[i]
                *path, leaf = key.split(".")
                for k in path:
                    dest = dest[k]
                del dest[leaf]
                self.assertIsNone(
                    kernel.evaluate(smaller, "baseline_total_delta")["value"]
                )
        self.assertIsNone(kernel.evaluate(rows[:2], "baseline_total_delta")["value"])

    def test_divergent_scope(self):
        rows = sample("replacement.json")
        rows[0]["scope"]["point"] = "A"
        rows[1]["scope"]["point"] = "B"
        result = kernel.evaluate(rows, "common_total_delta")
        self.assertEqual(result["reason"], "scope_changed")

    def test_raw_csv_json_conversion_sweep(self):
        with tempfile.TemporaryDirectory() as root:
            csv_path = Path(root) / "data.csv"
            json_path = Path(root) / "data.json"
            rng = random.Random(1209)
            for _ in range(100):
                a, b = rng.sample(range(20, 2000), 2)
                csv_path.write_text(
                    f"調査日,平均茎径,株数\n2026-06-01,{a / 100:.2f},6\n2026-06-08,{b / 100:.2f},7\n",
                    encoding="utf-8-sig",
                )
                obj = {
                    "samples": [
                        {
                            "key": "id2",
                            "date": "2026-06-08",
                            "stat": {"cm": f"{b / 1000:.3f}", "n": 7},
                        },
                        {
                            "key": "id1",
                            "date": "2026-06-01",
                            "stat": {"cm": f"{a / 1000:.3f}", "n": 6},
                        },
                    ]
                }
                json_path.write_text(json.dumps(obj))
                left = kernel.inspect(kernel.read(csv_path, E / "weekly.map.json"))
                right = kernel.inspect(kernel.read(json_path, E / "service.map.json"))
                self.assertEqual(
                    [r["question"] for r in left],
                    ["reported_delta", "sample_mean_delta"],
                )
                for x, y in zip(left, right):
                    for field in (
                        "question",
                        "value",
                        "unit",
                        "reason",
                        "status",
                        "limits",
                    ):
                        self.assertEqual(x[field], y[field])
                self.assertEqual(round(float(left[0]["value"]) * 100), b - a)
                self.assertIsNone(left[1]["value"])


class Directions(unittest.TestCase):
    def test_nonnegative_bounds_against_every_allocation(self):
        rows = sample("known_members_missing_breakdown.json")
        for total in range(161):
            rows[1]["value"] = str(total)
            # Enumerate every split between original and additional plants.
            deltas = {total - extra - 112 for extra in range(total + 1)}
            signs = {
                "increased" if v > 0 else "decreased" if v < 0 else "unchanged"
                for v in deltas
            }
            direction = kernel.evaluate(rows, "baseline_direction")
            amount = kernel.evaluate(rows, "baseline_total_delta")
            self.assertEqual(set(direction["basis"]["possible_directions"]), signs)
            self.assertEqual(
                direction["value"], next(iter(signs)) if len(signs) == 1 else None
            )
            self.assertEqual(
                amount["value"], str(min(deltas)) if len(deltas) == 1 else None
            )
            self.assertEqual(
                amount["basis"]["possible_delta"],
                {"min": str(min(deltas)), "max": str(max(deltas)), "unit": "fruit"},
            )

    def test_uncertain_with_zero_boundary(self):
        rows = sample("known_members_missing_breakdown.json")
        rows[1]["value"] = "112"
        ans = kernel.evaluate(rows, "baseline_direction")
        self.assertIsNone(ans["value"])
        self.assertEqual(
            ans["basis"]["possible_directions"], ["decreased", "unchanged"]
        )

    def test_no_claim_when_original_members_unverified(self):
        rows = sample("decline.json")
        self.assertEqual(
            kernel.evaluate(rows, "baseline_direction")["value"], "decreased"
        )
        del rows[0]["sample"]["members"]
        self.assertIsNone(kernel.evaluate(rows, "baseline_direction")["value"])

    def test_partial_component_tightens_bound(self):
        rows = sample("counts.csv")
        rows[2]["sample"].update(n=1, members=["K"])
        self.assertEqual(
            kernel.evaluate(rows, "baseline_direction")["value"], "decreased"
        )
        self.assertEqual(
            kernel.evaluate(rows, "baseline_total_delta")["basis"]["possible_delta"][
                "max"
            ],
            "-14",
        )
        self.assertIsNone(kernel.evaluate(rows, "baseline_total_delta")["value"])

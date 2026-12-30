# SPDX-License-Identifier: MIT
"""Public boundary tests. No deployed services or credentials."""

import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cetra_kernel as kernel


def load(name):
    return json.loads((ROOT / "examples" / name).read_text(encoding="utf-8"))


class Protocol(unittest.TestCase):
    def setUp(self):
        self.req = load("trap-request.json")

    def test_data_only_extension(self):
        current = kernel.decide(self.req)
        self.assertEqual(current["value"], "-6")
        self.assertIn("not_new_arrivals", current["limits"])
        self.assertEqual(current["basis"]["profile"]["entity"], "trap")
        self.assertEqual(
            current["basis"]["sources"][0]["source_refs"], ["R1@1", "R2@1"]
        )
        self.req["question"] = "sample_mean_delta"
        result = kernel.decide(self.req)
        self.assertEqual((result["value"], result["unit"]), ("-1", "insects/trap"))
        self.assertEqual(result["basis"]["weighting"], "equal_per_entity")
        self.req["question"] = "baseline_direction"
        self.assertEqual(kernel.decide(self.req)["value"], "decreased")
        self.req.pop("profiles")
        self.assertEqual(kernel.decide(self.req)["reason"], "unknown_metric")

    def test_do_not_confuse_unit_and_semantics(self):
        self.req["profiles"][0]["kind"] = "measurement"
        result = kernel.decide(self.req)
        self.assertEqual(result["reason"], "non_additive_metric")
        self.assertIsNone(result["value"])
        self.req["profiles"][0]["kind"] = "count"
        self.req["observations"][0]["unit"] = "kg"
        self.assertEqual(kernel.decide(self.req)["reason"], "metric_unit_conflict")

    def test_invalid_definitions_never_replace_builtins(self):
        for change in [
            {"metric": "visible_fruit@1"},
            {"kind": "unknown"},
            {"entity": "time"},
            {"requires": []},
            {"requires": ["x", "x"]},
            {"nonnegative": False},
            {"code": "unrecognized"},
            {"conversions": {"g": "0.1"}},
        ]:
            req = deepcopy(self.req)
            req["profiles"][0].update(change)
            self.assertEqual(kernel.decide(req)["status"], "invalid_input", change)

    def test_scope(self):
        del self.req["observations"][1]["scope"]["species"]
        out = kernel.decide(self.req)
        self.assertEqual(out["reason"], "scope_missing")
        self.assertEqual(out["checks"][0]["field"], "scope.species")
        self.req["observations"][1]["scope"]["species"] = "different"
        self.assertEqual(kernel.decide(self.req)["reason"], "scope_changed")

    def test_identity_and_lineage(self):
        a, b = self.req["observations"]
        b["sample"]["identity"] = "round_local"
        self.assertEqual(kernel.decide(self.req)["reason"], "identity_not_stable")
        b["source_refs"][0] = a["source_refs"][0]
        self.assertEqual(kernel.decide(self.req)["reason"], "source_reused")

    def test_envelope(self):
        for change in [
            {"schema": "later"},
            {"question": "future"},
            {"as_of": "2026-01-01"},
            {"pair": None},
            {"profiles": [None]},
            {"window": {}},
            {"observations": False},
        ]:
            self.assertEqual(
                kernel.decide(dict(self.req, **change))["status"], "invalid_input"
            )
        for value in (None, 42, "x", [], {}):
            self.assertEqual(kernel.decide(value)["reason"], "invalid_schema")

    def test_amount_bounds(self):
        doc = load("direction-request.json")
        for row in doc["observations"]:
            row.update(metric="harvest_mass@1", unit="g")
        ans = kernel.decide(doc)
        self.assertEqual(ans["value"], "decreased")
        self.assertEqual(
            ans["basis"]["possible_delta"],
            {"min": "-14/125", "max": "-17/1000", "unit": "kg"},
        )
        self.assertIn("not_confirmed_harvest", ans["limits"])

    def test_missing_method_version(self):
        for row in self.req["observations"]:
            row["method"] = "manual"
        self.assertEqual(kernel.decide(self.req)["reason"], "method_version_missing")

    def test_no_hidden_state(self):
        a = kernel.decide(self.req)
        snapshot = deepcopy(self.req)
        a["basis"]["profile"]["requires"].clear()
        a["basis"]["sources"][0]["source_refs"].clear()
        self.assertEqual(snapshot, self.req)
        self.assertNotEqual(a, kernel.decide(self.req))

    def test_cli_and_python(self):
        cmd = [sys.executable, "-m", "cetra_kernel", "run", "-"]
        ok = subprocess.run(
            cmd,
            input=json.dumps(self.req),
            text=True,
            capture_output=True,
            cwd=ROOT,
            check=True,
        )
        self.assertEqual(json.loads(ok.stdout), kernel.decide(self.req))
        for bad in ["{", "null", '{"duplicate":1,"duplicate":2}']:
            process = subprocess.run(
                cmd, input=bad, text=True, capture_output=True, cwd=ROOT, check=False
            )
            self.assertEqual(process.returncode, 2)
            self.assertEqual(json.loads(process.stdout)["status"], "invalid_input")


class ReadingAdapter(unittest.TestCase):
    def test_source_order_and_grouping(self):
        csv = (ROOT / "examples/traps.csv").read_text().splitlines()
        mapping = load("traps.map.json")
        base = load("trap-request.json")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "readings.csv"
            p.write_text("\n".join([csv[0], *reversed(csv[1:]), csv[-1]]))
            self.assertEqual(kernel.read(p, mapping), base["observations"])
            del mapping["constants"]["sample.identity"]
            rows = kernel.read(p, mapping)
            self.assertEqual(
                kernel.decide(dict(base, observations=rows))["reason"],
                "identity_not_stable",
            )
            self.assertEqual(
                kernel.decide(
                    dict(base, observations=rows, question="sample_mean_delta")
                )["value"],
                "-1",
            )
            for extra in [
                csv[-1][:-2] + "17",
                csv[-1].replace("R5@1", "R6@1").replace("B1", "B2"),
                csv[-1][:-2],
            ]:
                p.write_text("\n".join([*csv, extra]))
                with self.assertRaises(kernel.InputError):
                    kernel.read(p, mapping)

    def test_split_component_with_known_residual(self):
        # Both sets have a single continuing member. The reported part spans both
        # sets, but does not contain every member. Its breakdown tightens the bound.
        rows = load("known_members_missing_breakdown.json")
        a, b = rows
        a.update(value="10", sample={"members": ["A"], "complete": True})
        b.update(value="15", sample={"members": ["A", "B", "C"], "complete": True})
        child = dict(
            b,
            ref="part",
            part_of=b["ref"],
            value="7",
            sample={"members": ["A", "B"], "complete": True},
        )
        rows.append(child)
        ans = kernel.evaluate(rows, "baseline_direction")
        self.assertEqual(ans["value"], "decreased")
        self.assertEqual(ans["basis"]["possible_delta"]["max"], "-3")
        child["sample"]["values"] = {"A": "4", "B": "3"}
        self.assertEqual(kernel.evaluate(rows, "baseline_total_delta")["value"], "-6")


class Explanations(unittest.TestCase):
    def test_range_proof(self):
        result = kernel.decide(load("direction-request.json"))
        a, b = result["basis"]["selected_ranges"]
        self.assertEqual((a["min"], a["max"]), ("112", "112"))
        self.assertEqual((b["min"], b["max"]), ("0", "95"))
        self.assertEqual(result["basis"]["possible_delta"]["max"], "-17")

    def test_gap_location(self):
        result = kernel.evaluate(
            load("gap.json"),
            "time_mean",
            window={
                "start": "2026-06-01T00:00:00+09:00",
                "end": "2026-06-01T04:00:00+09:00",
            },
        )
        self.assertEqual(
            result["basis"]["missing_intervals"],
            [
                {
                    "start": "2026-05-31T16:00:00+00:00",
                    "end": "2026-05-31T17:00:00+00:00",
                }
            ],
        )

    def test_child_cannot_mix_identity_spaces(self):
        records = kernel.read(
            ROOT / "examples/counts.csv", ROOT / "examples/counts.map.json"
        )
        records[2]["sample"]["identity"] = "round_local"
        self.assertEqual(
            kernel.evaluate(records, "baseline_total_delta")["reason"],
            "invalid_component",
        )

    def test_rational_conversion_and_extension(self):
        doc = load("trap-request.json")
        p = doc["profiles"][0]
        p.update(
            kind="amount", metric="weight@1", unit="kg", conversions={"g": "0.001"}
        )
        for r in doc["observations"]:
            r.update(metric="weight@1", unit="g")
        ans = kernel.decide(doc)
        self.assertEqual(ans["basis"]["exact"], "-3/500")
        self.assertEqual(ans["value"], "-0.01")
        self.assertIn("rounded_for_display", ans["limits"])


class Diagnostics(unittest.TestCase):
    def test_request_a_targeted_correction(self):
        req = load("trap-request.json")
        a, b = req["observations"]
        del a["survey"]
        del b["scope"]["species"]
        del b["sample"]["complete"]
        result = kernel.decide(req)
        self.assertEqual(result["status"], "insufficient_data")
        checks = {c["field"]: c for c in result["checks"]}
        self.assertEqual(checks["survey"]["refs"], [a["ref"]])
        self.assertEqual(checks["scope.species"]["refs"], [b["ref"]])
        self.assertEqual(checks["sample.complete"]["refs"], [b["ref"]])
        self.assertEqual({c["action"] for c in checks.values()}, {"supply_evidence"})

    def test_raw_json_decimal_is_a_quantity_only(self):
        source = load("service.json")
        item = source["samples"][0]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "source.json"
            mapping = load("service.map.json")
            item["stat"]["cm"] = 1.1005
            path.write_text(json.dumps(source))
            rows = kernel.read(path, mapping)
            self.assertEqual(kernel.evaluate(rows, "reported_delta")["value"], "1.01")
            item["key"] = 1.1005
            path.write_text(json.dumps(source))
            with self.assertRaises(kernel.InputError):
                kernel.read(path, mapping)

    def test_pathological_input_sizes_and_self_reference(self):
        req = load("direction-request.json")
        row = req["observations"][0]
        row["source_refs"] = [row["ref"]]
        result = kernel.decide(req)
        self.assertEqual(result["evidence"], [row["ref"]])
        self.assertEqual(result["reason"], "source_reused")
        del row["source_refs"]
        row["value"] = 10**5000
        self.assertEqual(kernel.decide(req)["reason"], "invalid_number")


class Conformance(unittest.TestCase):
    def test_no_unreferenced_or_unsubstantiated_answer(self):
        import verify

        items = list(verify.vectors(False))
        results = [kernel.decide(req) for _, req, _ in items]
        verify.verify(items, results)
        for field, value in [("evidence", ["unknown"]), ("basis", {}), ("value", None)]:
            changed = deepcopy(results)
            changed[0][field] = value
            with self.assertRaises(ValueError):
                verify.verify(items, changed)
        for result in results:
            if result["checks"]:
                result["checks"][0].pop("action")
                break
        with self.assertRaises(ValueError):
            verify.verify(items, results)

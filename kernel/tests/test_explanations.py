# SPDX-License-Identifier: MIT
"""Additional checks for component times, bounds and conformance diagnostics."""

import json
import sys
import unittest
from collections import Counter, defaultdict
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
from itertools import combinations, product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cetra_kernel as kernel

# The tomato rules have a different verify.py at the repository root.
spec = spec_from_file_location("kernel_verifier", ROOT / "verify.py")
verify = module_from_spec(spec)
spec.loader.exec_module(verify)


class ExplanationTests(unittest.TestCase):
    def test_complete_explanation_on_every_replay(self):
        items = list(verify.vectors(True))
        answers = [kernel.decide(request) for _, request, _ in items]
        verify.verify(items, answers)
        for field in (
            "bounds",
            "same_sign_wrong_bounds",
            "limits",
            "exact",
            "source",
            "profile",
            "selection",
            "subtotal",
            "extra_exact",
            "check_ref",
        ):
            with self.subTest(field=field):
                changed = deepcopy(answers)
                for (key, _, _), answer in zip(items, changed):
                    basis = answer["basis"]
                    if field == "limits":
                        answer["limits"] = []
                    elif field == "check_ref" and answer["checks"]:
                        answer["checks"][0]["refs"] = ["unknown"]
                    elif field == "exact" and key == ("added_10", "sample_mean_delta"):
                        basis["exact"] = "-53/100"
                    elif key == ("decline", "baseline_direction"):
                        if field in ("bounds", "same_sign_wrong_bounds"):
                            lo, hi = ("1", "2") if field == "bounds" else ("-30", "-20")
                            basis["possible_delta"].update(min=lo, max=hi)
                        elif field == "source":
                            basis["sources"][0]["mapping"] = "another@1"
                        elif field == "profile":
                            basis["profile"] = {}
                        elif field == "selection":
                            basis["selected_ranges"][1]["max"] = "112"
                        elif field == "subtotal":
                            basis["subtotals"][0] = "0"
                        elif field == "extra_exact":
                            basis["exact"] = "0"
                self.assertNotEqual(changed, answers)
                with self.assertRaises(ValueError):
                    verify.verify(items, changed)

    def test_json_comparison(self):
        expected = {"a": [1, 2], "b": False}
        self.assertIsNone(verify.difference(expected, {"b": False, "a": [1, 2]}))
        for wrong in ({"a": [True, 2]}, {"a": [2, 1]}, {"b": 0}, {"extra": 1}):
            self.assertIsNotNone(verify.difference(expected, dict(expected, **wrong)))

    def test_bounds_without_fixture_context(self):
        request = json.loads((ROOT / "examples/direction-request.json").read_text())
        out = kernel.decide(request)
        verify.check_bounds(out)
        for lo, hi in [("1", "2"), ("-1", "0"), ("-2", "-5"), ("1/0", "5")]:
            with self.subTest(lo=lo, hi=hi), self.assertRaises(ValueError):
                wrong = deepcopy(out)
                wrong["basis"]["possible_delta"].update(min=lo, max=hi)
                verify.check_bounds(wrong)
        for key, value in [
            ("value", "increased"),
            ("limits", []),
            ("status", "review_required"),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify.check_bounds(dict(out, **{key: value}))
        total = dict(request, question="baseline_total_delta")
        with self.assertRaises(ValueError):
            verify.check_bounds(dict(kernel.decide(total), status="answered"))

    def test_observation_and_component_time(self):
        directory = ROOT / "examples"
        rows = kernel.read(directory / "counts.csv", directory / "counts.map.json")
        first, parent, part = rows
        cases = [
            (
                {"at": "2026-06-01T09:00:00+09:00"},
                {"at": "2026-06-08T09:00:00+09:00"},
                {"at": "2026-06-08T00:00:00.000Z"},
                {"at": "2026-06-08T00:00:00.000001Z"},
            ),
            (
                {"start": "2026-06-01T00:00:00Z", "end": "2026-06-01T01:00:00Z"},
                {
                    "start": "2026-06-08T09:00:00+09:00",
                    "end": "2026-06-08T10:00:00+09:00",
                },
                {"start": "2026-06-08T00:00:00Z", "end": "2026-06-08T01:00:00Z"},
                {"start": "2026-06-08T00:00:00Z", "end": "2026-06-08T01:01:00Z"},
            ),
            (
                first["time"],
                parent["time"],
                part["time"],
                dict(part["time"], zone="UTC"),
            ),
        ]
        for earlier, current, equivalent, different in cases:
            with self.subTest(time=current):
                first["time"], parent["time"], part["time"] = (
                    earlier,
                    current,
                    equivalent,
                )
                result = kernel.evaluate(rows, "baseline_total_delta")
                self.assertEqual(result["value"], "-14")
                self.assertEqual(result["basis"]["times"], [earlier, current])
                self.assertEqual(part["time"], equivalent)
                part["time"] = different
                result = kernel.evaluate(rows, "baseline_total_delta")
                self.assertEqual(result["reason"], "invalid_component")


def partitions(members):
    """Generate each partition by inserting the first plant into a block or alone."""
    if not members:
        yield []
        return
    first = members[0]
    for rest in partitions(members[1:]):
        yield [[first]] + rest
        for i, block in enumerate(rest):
            yield rest[:i] + [[first] + block] + rest[i + 1 :]


def layouts(members):
    """Report any subset of disjoint blocks, excluding the full parent as a part."""
    return sorted(
        {
            tuple(sorted(map(tuple, blocks)))
            for partition in partitions(members)
            for n in range(len(partition) + 1)
            for blocks in combinations(partition, n)
            if all(len(block) < len(members) for block in blocks)
        }
    )


def observation(ref, day, members, total):
    return {
        "ref": ref,
        "mapping": "test@1",
        "metric": "visible_fruit@1",
        "unit": "fruit",
        "statistic": "sum",
        "over": "plant",
        "scope": {"plot": "A", "cycle": "1"},
        "method": "visual@1",
        "time": {"at": f"2026-12-{day:02}T09:00:00+09:00"},
        "survey": f"S{day}",
        "value": total,
        "sample": {"members": list(members), "complete": True, "identity": "stable"},
    }


class BoundTests(unittest.TestCase):
    def test_all_small_disjoint_subtotals(self):
        # Enumerate plant counts independently of the kernel's interval formula.
        members = "ABCD"
        shapes = layouts(members)
        self.assertEqual(len(shapes), 51)
        counts = Counter()
        for blocks in shapes:
            for total in range(5):
                grouped = defaultdict(list)
                for values in product(range(total + 1), repeat=len(members)):
                    if sum(values) == total:
                        by_id = dict(zip(members, values))
                        key = tuple(sum(by_id[m] for m in block) for block in blocks)
                        grouped[key].append(values)
                for subtotals, feasible in grouped.items():
                    current = observation("new", 2, members, total)
                    parts = [
                        dict(observation(f"part{i}", 2, block, q), part_of="new")
                        for i, (block, q) in enumerate(zip(blocks, subtotals))
                    ]
                    for k in (1, 2, 3):
                        rows = [observation("old", 1, members[:k], 2), current, *parts]
                        changes = {sum(v[:k]) - 2 for v in feasible}
                        directions = {
                            "decreased"
                            if x < 0
                            else "increased"
                            if x > 0
                            else "unchanged"
                            for x in changes
                        }
                        bounds = dict(
                            min=str(min(changes)), max=str(max(changes)), unit="fruit"
                        )
                        direction = (
                            next(iter(directions)) if len(directions) == 1 else None
                        )
                        delta = str(next(iter(changes))) if len(changes) == 1 else None
                        for q, expected in [
                            ("baseline_direction", direction),
                            ("baseline_total_delta", delta),
                        ]:
                            result = kernel.evaluate(rows, q)
                            self.assertEqual(
                                result["basis"].get("possible_delta"), bounds, rows
                            )
                            self.assertEqual(result["value"], expected, rows)
                            self.assertEqual(
                                result["status"] == "answered",
                                expected is not None,
                                rows,
                            )
                            if q == "baseline_direction":
                                self.assertEqual(
                                    set(result["basis"]["possible_directions"]),
                                    directions,
                                )
                                self.assertEqual(
                                    "magnitude_unknown" in result["limits"],
                                    direction is not None and delta is None,
                                )
                        counts[direction] += 1
        self.assertEqual(sum(counts.values()), 4530)
        self.assertEqual(
            counts, {"decreased": 2092, "increased": 876, "unchanged": 605, None: 957}
        )

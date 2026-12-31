# SPDX-License-Identifier: MIT
"""Offline, implementation-independent checks. Reads no application data."""

import argparse
import json
from fractions import Fraction
from itertools import permutations
from pathlib import Path


def vectors(expanded):
    cases = json.loads(
        Path(__file__).with_name("cases.json").read_text(encoding="utf-8")
    )
    for case in cases["examples"]:
        for test in case["tests"]:
            key = (case["name"], test["question"])
            opts = {k: v for k, v in test.items() if k != "expect"}
            if "profiles" in case:
                opts["profiles"] = case["profiles"]
            orders = (
                permutations(case["observations"])
                if expanded
                else [case["observations"]]
            )
            for order in orders:
                for repeats in (1, 2) if expanded else (1,):
                    yield (
                        key,
                        dict(
                            schema="cetra.kernel.request/1",
                            observations=list(order) * repeats,
                            **opts,
                        ),
                        test["expect"],
                    )


def difference(expected, actual, path="result"):
    """Report the first differing field without printing any submitted data."""
    if type(expected) is not type(actual):
        return path
    if isinstance(expected, dict):
        if expected.keys() != actual.keys():
            return path
        pairs = expected.items()
    elif isinstance(expected, list):
        if len(expected) != len(actual):
            return path
        pairs = enumerate(expected)
    else:
        return None if expected == actual else path
    for key, value in pairs:
        mismatch = difference(value, actual[key], f"{path}.{key}")
        if mismatch:
            return mismatch
    return None


def endpoints(interval):
    lo, hi = Fraction(interval["min"]), Fraction(interval["max"])
    if lo > hi or (str(lo), str(hi)) != (interval["min"], interval["max"]):
        raise ValueError("Expected ordered, reduced rational bounds")
    return lo, hi


def check_bounds(result):
    """Cross-check the arithmetic even if a fixture is edited to match a bad answer."""
    basis = result["basis"]
    if "possible_delta" not in basis:
        return
    try:
        earlier, later = basis["selected_ranges"]
        a, b = endpoints(earlier)
        c, d = endpoints(later)
        interval = basis["possible_delta"]
        lo, hi = endpoints(interval)
    except (KeyError, TypeError, ZeroDivisionError, ValueError) as error:
        raise ValueError("Invalid comparison ranges") from error
    if (lo, hi) != (c - b, d - a) or interval["unit"] != basis["profile"]["unit"]:
        raise ValueError("Difference contradicts the selected ranges or unit")
    if basis["subtotals"] != [str(a) if a == b else None, str(c) if c == d else None]:
        raise ValueError("Subtotals contradict the selected ranges")

    answered = result["status"] == "answered"
    if result["question"] == "baseline_direction":
        signs = []
        if lo < 0:
            signs.append("decreased")
        if lo <= 0 <= hi:
            signs.append("unchanged")
        if hi > 0:
            signs.append("increased")
        if (
            basis.get("possible_directions") != signs
            or answered != (len(signs) == 1)
            or result["value"] != (signs[0] if answered else None)
            or result["unit"] is not None
            or "exact" in basis
        ):
            raise ValueError("Direction contradicts difference bounds")
        if ("magnitude_unknown" in result["limits"]) != (answered and lo != hi):
            raise ValueError("Incorrect magnitude caveat")
    elif (
        answered != (lo == hi)
        or basis.get("exact") != (str(lo) if answered else None)
        or result["unit"] != (interval["unit"] if answered else None)
    ):
        raise ValueError("Exact difference contradicts bounds")


def verify(items, results):
    if not isinstance(results, list) or len(items) != len(results):
        raise ValueError(f"Expected an array with {len(items)} decisions")
    for index, ((key, request, expect), result) in enumerate(zip(items, results)):
        # Every permutation and replay must match the same complete decision.
        required = {
            "question": key[1],
            "schema": "cetra.kernel.result/1",
            "rules": "cetra.kernel/0.1.0-dev.3",
            **expect,
        }
        mismatch = difference(required, result)
        if mismatch:
            raise ValueError(f"Result {index} differs at {mismatch} for {key}")
        refs = {r["ref"] for r in request["observations"]}
        evidence = result["evidence"]
        if not set(evidence) <= refs or len(set(evidence)) != len(evidence):
            raise ValueError(f"Bad reference at {index}")
        if result["status"] == "answered":
            sources = result["basis"]["sources"]
            if not evidence or [s["ref"] for s in sources] != evidence:
                raise ValueError(f"Invalid sources at {index}")
        if any(not set(check["refs"]) <= refs for check in result["checks"]):
            raise ValueError(f"Invalid check references at {index}")
        check_bounds(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expanded", action="store_true")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--emit-inputs", action="store_true")
    group.add_argument("--answers", type=Path)
    args = parser.parse_args()
    items = list(vectors(args.expanded))
    if args.emit_inputs:
        print(json.dumps([request for _, request, _ in items]))
    else:
        try:
            verify(items, json.loads(args.answers.read_text(encoding="utf-8")))
        except (OSError, ValueError) as error:
            parser.error(str(error))
        print(f"{len(items)} decisions passed")


if __name__ == "__main__":
    main()

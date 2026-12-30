# SPDX-License-Identifier: MIT
"""Offline, implementation-independent checks. Reads no application data."""

import argparse
import json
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


def verify(items, results):
    if not isinstance(results, list) or len(items) != len(results):
        raise ValueError(f"Expected an array with {len(items)} decisions")
    baseline = {}
    for index, ((key, request, expect), result) in enumerate(zip(items, results)):
        if not isinstance(result, dict):
            raise TypeError(f"Result {index} is not an object")
        required = {
            "question": key[1],
            "schema": "cetra.kernel.result/1",
            "rules": "cetra.kernel/0.1.0-dev.1",
            **expect,
        }
        if not required.items() <= result.items():
            raise ValueError(f"Result {index} differs from the fixture for {key}")
        if (
            not all(
                isinstance(result.get(k), list)
                for k in ("evidence", "checks", "limits")
            )
            or not isinstance(result.get("basis"), dict)
            or not isinstance(result.get("reason"), str)
        ):
            raise ValueError(f"Missing decision context at {index}")
        refs = {r["ref"] for r in request["observations"]}
        evidence = result["evidence"]
        if not all(isinstance(ref, str) and ref in refs for ref in evidence) or len(
            set(evidence)
        ) != len(evidence):
            raise ValueError(f"Bad reference at {index}")
        if result["status"] == "answered":
            basis = result["basis"]
            if (
                not evidence
                or result["checks"]
                or not isinstance(basis.get("profile"), dict)
                or not isinstance(basis.get("sources"), list)
                or any(not isinstance(s, dict) for s in basis["sources"])
                or [s.get("ref") for s in basis["sources"]] != evidence
            ):
                raise ValueError(f"Invalid evidence or checks at {index}")
            if key[1] == "baseline_direction":
                if basis.get("possible_directions") != [
                    result["value"]
                ] or not basis.get("possible_delta"):
                    raise ValueError(f"Unsubstantiated direction at {index}")
            elif not isinstance(basis.get("exact"), str):
                raise ValueError(f"Missing exact quantity at {index}")
        elif (
            not result["checks"]
            or "unit" not in result
            or result["unit"] is not None
            or any(
                not isinstance(check, dict)
                or not {"code", "field", "action", "refs"} <= check.keys()
                for check in result["checks"]
            )
        ):
            raise ValueError(f"Missing hold or unexpected unit at {index}")
        if baseline.setdefault(key, result) != result:
            raise ValueError(f"Order or replay changed the result at {index}")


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
        verify(items, json.loads(args.answers.read_text(encoding="utf-8")))
        print(f"{len(items)} decisions passed")


if __name__ == "__main__":
    main()

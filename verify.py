"""Compare an independent implementation's JSON results with the packaged cases."""

import argparse
import json
from itertools import permutations, product
from pathlib import Path


def same(actual, expected):
    if type(expected) in (int, float):
        return type(actual) in (int, float) and actual == expected
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(
            same(actual[k], v) for k, v in expected.items()
        )
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(
            same(a, b) for a, b in zip(actual, expected)
        )
    return actual == expected


def expand(case, stem):
    # Only packaged fixtures are expanded. Large stem cohorts use reversal.
    data = case["input"]
    keys = [
        key
        for key in ("observations", "harvest_reports")
        if isinstance(data.get(key), list)
    ]

    def orders(rows):
        return (rows, rows[::-1]) if stem else permutations(rows)

    for i, choices in enumerate(product(*(orders(data[k]) for k in keys)), 1):
        for copies in (1, 2):
            rows = {k: list(v) * copies for k, v in zip(keys, choices)}
            label = f"{case['name']} (order {i}, copies {copies})"
            yield {**case, "name": label, "input": {**data, **rows}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("answers", type=Path, nargs="?", help="JSON array in case order")
    group.add_argument("--emit-inputs", action="store_true", help="print only inputs")
    parser.add_argument("--expanded", action="store_true", help="vary order and replay")
    parser.add_argument("--stem", action="store_true", help="check stem aggregates")
    args = parser.parse_args()
    filename = "stem-cases.json" if args.stem else "cases.json"
    cases = json.loads(Path(__file__).with_name(filename).read_text(encoding="utf-8"))
    if args.expanded:
        cases = [item for case in cases for item in expand(case, args.stem)]
    if args.emit_inputs:
        print(json.dumps([case["input"] for case in cases]))
        return 0
    try:
        results = json.loads(args.answers.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        parser.error("Cannot read answers as JSON")
    if not isinstance(results, list) or len(results) != len(cases):
        parser.error(f"Expected an array of {len(cases)} decisions")
    failures = [
        case["name"]
        for case, answer in zip(cases, results)
        if not same(answer, case["expected"])
    ]
    for name in failures:
        print(f"Failed: {name}")
    print(f"{len(cases) - len(failures)}/{len(cases)} cases passed")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())

"""Check the latest pair independently by enumerating legal survey orders."""

# SPDX-License-Identifier: MIT
import json
import sys
from itertools import combinations, combinations_with_replacement, permutations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from decide import decide


def check():
    template = json.loads((ROOT / "sample.json").read_text(encoding="utf-8"))[
        "observations"
    ][0]
    totals = {"comparable": 0, "survey_order_uncertain": 0}
    for n in (2, 3, 4):
        orders = list(permutations(range(n)))
        for windows in combinations_with_replacement(combinations(range(8), 2), n):
            # An earlier survey in the permutation cannot start strictly
            # after a later survey has finished. Touching windows can swap.
            pairs = {
                order[-2:]
                for order in orders
                if all(
                    windows[i][0] <= windows[j][1] for i, j in combinations(order, 2)
                )
            }
            rows, choices = [], []
            for i, bounds in enumerate(windows):
                for j, t in enumerate(bounds):
                    rows.append(
                        dict(
                            template,
                            id=f"{i}{j}",
                            survey_id=f"S{i}",
                            at=f"2026-12-07T0{t}:00:00Z",
                            fruit_count=100 + 7 * i + j,
                        )
                    )
                choices.append(
                    {
                        "survey_id": f"S{i}",
                        "accepted": f"{i}0@1",
                        "rejected": [f"{i}1@1"],
                        "reason": "duplicate_count",
                        "resolved_by": "reviewer",
                    }
                )
            fruit = decide(
                {"plot": "tomato-a", "observations": rows, "resolution": choices}
            )["fruit"]
            if len(pairs) == 1:
                a, b = next(iter(pairs))
                expected = ("comparable", "answered", 7 * (b - a))
                if fruit["evidence"] != [f"{a}0@1", f"{b}0@1"]:
                    raise AssertionError((windows, fruit))
            else:
                expected = ("survey_order_uncertain", "review_required", None)
            if (fruit["reason"], fruit["status"], fruit["change"]) != expected:
                raise AssertionError((windows, expected, fruit))
            totals[expected[0]] += 1
    if totals != {"comparable": 153, "survey_order_uncertain": 35778}:
        raise AssertionError(totals)
    print("35,931 multi-interval checks passed (Python)")


if __name__ == "__main__":
    check()

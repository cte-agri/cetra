"""Optional development check. No schema dependency is needed by the rules."""

# SPDX-License-Identifier: MIT
import json
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def validator(name):
    schema = load(name + ".schema.json")
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def reject(schema, data):
    if schema.is_valid(data):
        raise SystemExit(f"Unexpectedly accepted {data}")


def check(prefix):
    inputs = validator(prefix + "input")
    outputs = validator(prefix + "result")
    cases = load(prefix + "cases.json")
    if len({c["name"] for c in cases}) != len(cases):
        raise SystemExit("Fixture names must be unique")
    for case in cases:
        expected = case["expected"]
        outputs.validate(expected)
        # Validate the original envelope even when the kernel will discard an
        # old revision or select a different series before checking survey IDs.
        if case.get("input_schema_valid", True):
            inputs.validate(case["input"])
        elif inputs.is_valid(case["input"]):
            raise SystemExit(f"Schema unexpectedly accepted: {case['name']}")
    print(f"{len(cases)} {prefix}fixture results satisfy the schema")
    return inputs, outputs


if __name__ == "__main__":
    request, result = check("")
    stem, aggregate = check("stem-")
    sample = load("sample.json")
    request.validate(sample)
    reject(request, dict(sample, as_of=None))
    reject(request, dict(sample, resolution=[]))
    reject(
        request,
        dict(
            sample, observations=[dict(sample["observations"][0], members=["A", "A"])]
        ),
    )
    value = load("cases.json")[0]["expected"]
    reject(
        result, dict(value, fruit=dict(value["fruit"], reason="survey_order_uncertain"))
    )
    example = load("stem-cases.json")[0]
    reject(stem, dict(example["input"], weighting="unknown"))
    value = example["expected"]
    reject(
        aggregate,
        dict(
            value, definition=dict(value["definition"], aggregation_unit="measurement")
        ),
    )
    reject(
        aggregate, {"rules": value["rules"], "reason": "plants_changed", "groups": []}
    )
    answered = load("cases.json")[0]["expected"]
    fruit = answered["fruit"]
    reject(result, dict(answered, fruit=dict(fruit, status="review_required")))
    reject(
        result, dict(answered, fruit={k: v for k, v in fruit.items() if k != "basis"})
    )
    reject(
        result,
        dict(
            answered,
            fruit=dict(fruit, basis=dict(fruit["basis"], survey_identity="time_only")),
        ),
    )
    held = next(
        c["expected"]
        for c in load("cases.json")
        if c["expected"]["fruit"]["change"] is None
    )
    reject(result, dict(held, fruit=dict(held["fruit"], basis=fruit["basis"])))
    reject(
        result,
        dict(answered, harvest=dict(answered["harvest"], status="insufficient_data")),
    )
    reject(aggregate, dict(value, status="review_required"))

    legacy = next(
        c["expected"]
        for c in load("cases.json")
        if len(c["expected"]["fruit"].get("notes", [])) == 2
    )
    for note in ("time_only", "conditions_assumed"):
        reject(result, dict(legacy, fruit=dict(legacy["fruit"], notes=[note])))
    reject(result, dict(legacy, mode="strict"))
    reject(
        result,
        dict(answered, fruit=dict(fruit, basis=dict(fruit["basis"], method="assumed"))),
    )

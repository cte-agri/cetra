# SPDX-License-Identifier: MIT
"""Optional development check. Install jsonschema only for this script."""

import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cetra_kernel
import verify


def validator(name):
    schema = json.loads(
        (ROOT / "schemas" / "cetra-kernel" / (name + ".schema.json")).read_text()
    )
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def main():
    request = validator("request")
    response = validator("result")
    items = list(verify.vectors(True))
    answers = []
    for _, doc, _ in items:
        request.validate(doc)
        ans = cetra_kernel.decide(doc)
        response.validate(ans)
        answers.append(ans)
    verify.verify(items, answers)
    for source in (ROOT / "examples").glob("*-request.json"):
        doc = json.loads(source.read_text())
        request.validate(doc)
        response.validate(cetra_kernel.decide(doc))
    for bad in ({"as_of": "today"}, {"schema": "later"}, {"question": "unknown"}):
        wrong = dict(items[0][1], **bad)
        if request.is_valid(wrong):
            raise ValueError("Unknown options must fail closed")
        response.validate(cetra_kernel.decide(wrong))
    for bad in [
        dict(answers[0], value=None),
        dict(answers[0], evidence=[]),
        dict(answers[0], status="selection_required"),
    ]:
        if response.is_valid(bad):
            raise ValueError("Invalid decision accepted")
    print(f"{len(items)} requests and decisions passed schema and fixture checks")


if __name__ == "__main__":
    main()

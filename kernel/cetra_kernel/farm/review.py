# SPDX-License-Identifier: MIT
"""Local, blinded reference answers. The evaluator does not supply ground truth."""

import json
import os
import re
from collections import Counter
from fractions import Fraction

from ..primitives import Stop, instant, text
from .profiles import TableError, read_json

FORM = "cetra.report-review/1"
LABEL = ("expected", "value", "reviewer", "reviewed_at", "reason")
OUTCOMES = ("match", "unsupported", "missed", "wrong_value", "wrong_strength")


def _context(result):
    item = {k: result[k] for k in ("case", "group", "metric", "from", "to")}
    # Blind review needs every input, including rejected and already covered rows.
    refs = set(result["basis"]["revisions"])
    for check in result["basis"].get("record_checks", []):
        for k in ("surveys", "work", "weights"):
            refs.update(check.get(k, []))
    item["lines"] = sorted(refs)
    return item


def review_form(report):
    """No predicted result, limits, suggested next step or generated reference answer."""
    return {
        "schema": FORM,
        "question": report["question"],
        "options": report["options"],
        "cases": [dict(_context(r), **dict.fromkeys(LABEL)) for r in report["results"]],
    }


def write_review(report, path, *, previous=None):
    form = review_form(report)
    stats = {"cases": len(form["cases"]), "carried": 0, "retired": 0}
    if previous is not None:
        prior = _check_form(report, previous)
        known = {entry["case"]: entry for entry in form["cases"]}
        seen = set()
        for item in prior["cases"]:
            if (
                not isinstance(item, dict)
                or not text(item.get("case"))
                or item["case"] in seen
            ):
                raise TableError("Invalid or duplicate case reference.")
            key = item["case"]
            seen.add(key)
            if not all(k in item for k in LABEL):
                raise TableError("Incomplete review sheet.")
            if _label(item, report["question"]) is None:
                continue
            if key not in known:
                stats["retired"] += 1
                continue
            row = known[key]
            if set(item) != set(row) or any(
                item[k] != v for k, v in row.items() if k not in LABEL
            ):
                raise TableError("Review context changed.")
            row.update({k: item[k] for k in LABEL})
            stats["carried"] += 1
    write_private(form, path)
    return stats


def write_private(form, path):
    data = json.dumps(form, ensure_ascii=False, indent=2, allow_nan=False)
    # Do not overwrite earlier field work or inherit permissive default file modes.
    with os.fdopen(
        os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600),
        "w",
        encoding="utf-8",
    ) as f:
        f.write(data + "\n")


def _label(item, question):
    if all(item[k] is None for k in LABEL):
        return None
    if not all(text(item[k]) for k in ("reviewer", "reason", "reviewed_at")):
        raise TableError(
            "Supply reviewer, reason and timestamp for each reference answer."
        )
    try:
        instant(item["reviewed_at"])
    except Stop:
        raise TableError("Expected reviewed_at with a UTC offset.") from None
    status = item["expected"]
    v = item["value"]
    if status == "hold" and v is None:
        return status, None
    if status == "answered" or status == "conditional" and question == "mass_direction":
        if question == "mass_delta":
            if (
                text(v)
                and len(v) <= 64
                and re.fullmatch(r"-?[0-9]+(?:\.[0-9]+|/[1-9][0-9]*)?", v)
            ):
                return status, Fraction(v)
        elif v in ("increased", "unchanged", "decreased"):
            return status, v
    raise TableError("Check expected status and value against the question.")


def _check_form(report, reviews):
    form = read_json(reviews)
    if (
        not isinstance(form, dict)
        or set(form) != {"schema", "question", "cases", "options"}
        or form["schema"] != FORM
        or form["question"] != report["question"]
        or form["options"] != report["options"]
        or not isinstance(form["cases"], list)
    ):
        raise TableError("Review sheet does not match this comparison.")
    return form


def score_reviews(report, reviews, *, details=False):
    """Only labeled, matching pairs count towards accuracy. Stale labels are rejected."""
    form = _check_form(report, reviews)
    current = {r["case"]: r for r in report["results"]}
    counts = Counter()
    states = ("answered", "conditional", "hold")
    matrix = {expected: dict.fromkeys(states, 0) for expected in states}
    directions = Counter()
    seen = set()
    errors = []
    for entry in form["cases"]:
        if not isinstance(entry, dict) or not text(entry.get("case")):
            raise TableError("Invalid case reference.")
        key = entry["case"]
        if key in seen:
            raise TableError("Duplicate human label. Resolve disagreements first.")
        seen.add(key)
        if key not in current:
            raise TableError(
                "Stale case. Check revisions, selections and scope before labeling again."
            )
        r = current[key]
        context = _context(r)
        if set(entry) != set(context).union(LABEL) or any(
            entry[k] != v for k, v in context.items()
        ):
            raise TableError("Review context changed.")
        label = _label(entry, report["question"])
        if label is None:
            continue
        expected, value = label
        matrix[expected][r["status"]] += 1
        if expected == "hold":
            outcome = "match" if r["status"] == "hold" else "unsupported"
        elif r["status"] == "hold":
            outcome = "missed"
        else:
            actual = (
                Fraction(r["value"])
                if report["question"] == "mass_delta"
                else r["value"]
            )

            def sign(v):
                if report["question"] == "mass_delta":
                    return (v > 0) - (v < 0)
                return {"increased": 1, "decreased": -1, "unchanged": 0}[v]

            a, b = sign(actual), sign(value)
            directions[
                "same" if a == b else "reversed" if a * b < 0 else "zero_mismatch"
            ] += 1
            if actual != value:
                outcome = "wrong_value"
            elif r["status"] != expected:
                outcome = "wrong_strength"
            else:
                outcome = "match"
        counts[outcome] += 1
        if details and outcome != "match":
            errors.append({"case": key, "outcome": outcome})
    n = sum(counts.values())
    result = {
        "pairs": len(current),
        "labeled": n,
        "unlabeled": len(current) - n,
        "errors": n - counts["match"],
        "error_percent": round(100 * (n - counts["match"]) / n, 2) if n else None,
        "outcomes": {key: counts[key] for key in OUTCOMES},
    }
    measured = sum(directions.values())
    result["expected_by_observed"] = matrix
    result["direction_checks"] = {
        "compared": measured,
        "reversed": directions["reversed"],
        "zero_mismatch": directions["zero_mismatch"],
        "error_percent": round(100 * (measured - directions["same"]) / measured, 2)
        if measured
        else None,
    }
    if details:
        result["disagreements"] = errors
    return result

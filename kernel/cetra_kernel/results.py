# SPDX-License-Identifier: MIT
"""A common read-only projection. Native decisions remain the audit record."""

from copy import deepcopy

from .primitives import INVALID, MISSING, REVIEW, SELECT


def as_result(decision):
    """Present a single native decision without rounding, inferring IDs or promoting a hold."""
    rules = decision["rules"]
    family = rules.split("/", 1)[0]
    original = decision["status"]
    basis = decision["basis"]
    if family == "cetra.kernel":
        if original not in ("answered", INVALID, MISSING, REVIEW, SELECT):
            raise ValueError("Unknown kernel status.")
        status = "answered" if original == "answered" else "hold"
        value = basis.get("exact", decision["value"])
        unit = decision["unit"]
        reasons = [decision["reason"]]
        evidence = decision["evidence"]
        checks = decision["checks"]
        assumed = basis.get("assumptions", [])
    elif family in ("cetra.farm", "cetra.reports"):
        if original not in ("answered", "conditional", "hold"):
            raise ValueError("Unknown farm status.")
        status = original
        assumed = decision["assumed"]
        if family == "cetra.farm":
            value = decision["exact"]
            unit = decision["unit"]
            checks = decision["reasons"]
            reasons = [item["code"] for item in checks]
            evidence = []
        else:
            value = decision["value"]
            unit = (
                decision["delta_unit"] if decision["question"] == "mass_delta" else None
            )
            evidence = basis["revisions"]
            reasons = decision["reasons"]
            checks = [
                {"code": code, "action": action}
                for code, action in zip(reasons, decision["next"])
            ]
    else:
        raise ValueError("Expected a kernel, farm or report decision.")
    if status != "hold" and not isinstance(value, str):
        raise ValueError("Expected an exact value or a direction.")
    # Preserve source-specific scope and qualifications, including any untested conditions.
    fields = (
        "question",
        "metric",
        "case",
        "group",
        "from",
        "to",
        "elapsed_days",
        "unrecorded_days",
        "farm",
        "profile",
        "conditions_checked",
        "conditions_unchecked",
        "unused_columns",
        "reported",
        "reported_unit",
        "reversed",
        "direction",
        "exact_delta",
        "delta_unit",
    )
    return deepcopy(
        {
            "schema": "cetra.result/1",
            "rules": rules,
            "source_status": original,
            "status": status,
            "value": None if status == "hold" else value,
            "unit": unit,
            "evidence": evidence,
            "basis": basis,
            "possible_delta": decision.get(
                "possible_delta", basis.get("possible_delta")
            ),
            "reasons": reasons,
            "checks": checks,
            "assumed": assumed,
            "limits": decision["limits"],
            "context": {k: decision[k] for k in fields if k in decision},
        }
    )

# SPDX-License-Identifier: MIT
"""Exact time at risk for group-level records, using local half-open intervals."""

from fractions import Fraction

from ..primitives import elapsed_days
from .profiles import TableError


def index_segments(rows, rule, *, parse_time, parse_number):
    if not rule.get("period") or len(rule["per"]) != 1:
        raise TableError(
            "Exposure schedules require a period metric with one denominator."
        )
    item = rule["per"][0]["column"]
    groups = {}
    for i, r in enumerate(rows, 1):
        if set(r) != {"group", "start", "end", item}:
            raise TableError(
                f"Exposure row {i} needs exactly group, start, end, {item}."
            )
        group = str(r["group"]).strip() if r["group"] is not None else ""
        start, end = (parse_time(r[k], k, i) for k in ("start", "end"))
        quantity = parse_number(r[item], item, i)
        if (
            not group
            or start >= end
            or quantity < 0
            or (item in rule.get("whole", []) and quantity.denominator != 1)
        ):
            raise TableError(f"Invalid group, interval or {item} on exposure row {i}.")
        groups.setdefault(group, set()).add((start, end, quantity))
    return {group: sorted(parts) for group, parts in groups.items()}


def exposure(segments, start, end):
    """Clip at the report boundaries. Positive overlap or uncovered time blocks the rate."""
    cursor = start
    total = Fraction()
    used = []
    for left, right, amount in segments:
        if right <= start:
            continue
        if left >= end:
            break
        left, right = max(start, left), min(end, right)
        if left != cursor:
            code = "exposure_gap" if left > cursor else "exposure_overlap"
            return None, {
                "code": code,
                "start": str(min(left, cursor)),
                "end": str(left if left > cursor else min(right, cursor)),
            }
        span = elapsed_days(right - left)
        total += amount * span
        used.append(
            {
                "start": left.isoformat(),
                "end": right.isoformat(),
                "quantity": str(amount),
                "days": str(span),
            }
        )
        cursor = right
    if cursor != end:
        return None, {"code": "exposure_gap", "start": str(cursor), "end": str(end)}
    if not total:
        return None, {"code": "exposure_zero", "start": str(start), "end": str(end)}
    return total, used

# SPDX-License-Identifier: MIT
"""Disjoint decomposition and exact ranges for additive quantities."""

from fractions import Fraction

from .primitives import REVIEW, need


def require_part(part, parent):
    need(
        all(
            part.get(k) == parent.get(k)
            for k in (
                "survey",
                "scope",
                "when",  # normalized instants/intervals, or date plus named zone
                "metric",
                "canonical",
                "method",
                "statistic",
                "over",
            )
        )
        and part["statistic"] == "sum"
        and part["over"] != "time"
        and part["complete"]
        and parent["complete"]
        and part["members"]
        and part["members"] < parent["members"]
        and part["sample"].get("identity", "stable")
        == parent["sample"].get("identity", "stable")
        and part["number"] is not None
        and parent["number"] is not None,
        "invalid_component",
        "part_of",
        REVIEW,
    )
    if parent["values"]:
        need(
            sum(parent["values"][m][0] for m in part["members"]) == part["number"],
            "component_total_conflict",
            "part_of",
            REVIEW,
        )
        if part["values"]:
            need(
                all(v == parent["values"][m] for m, v in part["values"].items()),
                "component_value_conflict",
                "sample.values",
                REVIEW,
            )


def require_partition(parts, parent):
    members = set()
    total = Fraction()
    for part in parts:
        need(
            not members.intersection(part["members"]),
            "component_overlap",
            "part_of",
            REVIEW,
        )
        members.update(part["members"])
        total += part["number"]
    need(
        total <= parent["number"]
        and (members != parent["members"] or total == parent["number"]),
        "component_total_conflict",
        "part_of",
        REVIEW,
    )


def bounds(row, selected, parts):
    """Tight range over disjoint parts plus their unreported remainder."""
    if row["values"]:
        total = sum(row["values"][member][0] for member in selected)
        return total, total
    if row["members"] == selected:
        return row["number"], row["number"]
    remaining = row["members"].copy()
    residual = row["number"]
    blocks = []
    for part in parts:
        remaining -= part["members"]
        residual -= part["number"]
        if part["values"]:
            blocks.extend(({k}, v[0]) for k, v in part["values"].items())
        else:
            blocks.append((part["members"], part["number"]))
    if remaining:
        blocks.append((remaining, residual))
    low = high = Fraction()
    for members, quantity in blocks:
        if members <= selected:
            low += quantity
        if members & selected:
            high += quantity
    return low, high

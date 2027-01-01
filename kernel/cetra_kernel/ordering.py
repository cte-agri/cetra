# SPDX-License-Identifier: MIT
"""Order validated observations. No clock reading or conversion to a guessed zone."""

from datetime import datetime


def calendar_distance(start, end):
    """Count dates between two successive records, without imputing missing values."""
    elapsed = (end - start).days
    return {"elapsed_days": elapsed, "unrecorded_days": max(0, elapsed - 1)}


def observation_span(span, precision, midnight_is_exact):
    # Spreadsheet import can turn a calendar date into a datetime at 00:00.
    start, end = span
    if precision not in (None, "day", "instant"):
        raise ValueError("time_precision must be day or instant.")
    if precision == "instant" and start != end:
        raise ValueError("an instant requires an explicit clock.")
    if precision == "day" and (
        start.date() != end.date() or start.time() != datetime.min.time()
    ):
        raise ValueError("day conflicts with the stated time or year.")
    if (
        start == end
        and start.time() == datetime.min.time()
        and precision != "instant"
        and (precision == "day" or not midnight_is_exact)
    ):
        end = datetime.combine(start.date(), datetime.max.time())
    return start, end


def precedes(end, start, *, exclusive=False):
    """Time bounds are closed unless an interval explicitly excludes its end."""
    return end < start or (exclusive and end == start)


def ordered_groups(records):
    """Merge intersecting closed survey spans, including indirect overlaps."""

    def key(row):
        return row["when"], row["_latest"]

    by_survey = {}
    for row in sorted(records, key=key):
        by_survey.setdefault(row.get("survey") or row["when"], []).append(row)
    buckets = []
    right = None
    for rows in by_survey.values():
        end = max(row["_latest"] for row in rows)
        if right is not None and not precedes(right, rows[0]["when"]):
            buckets[-1].extend(rows)
            right = max(right, end)
        else:
            buckets.append(rows)
            right = end
    for bucket in buckets:
        bucket.sort(key=key)
    return buckets

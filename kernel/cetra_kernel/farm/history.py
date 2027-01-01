# SPDX-License-Identifier: MIT
"""Replay a caller-authorized revision log. No database, clock or implicit current state."""

import json
from datetime import timedelta

from ..primitives import Stop, instant, text
from .profiles import TableError, read_json


def _instant(value, field):
    try:
        return instant(value)
    except Stop:
        raise TableError(
            f"{field} requires an ISO timestamp with UTC offset."
        ) from None


def _utc(value):
    return value.isoformat().replace("+00:00", "Z")


def _local_time(entry, observed):
    """The event's explicit offset also defines the local clock for its table row."""
    stamp = entry["observed_at"]
    offset = 0
    if not stamp.endswith("Z"):
        offset = (int(stamp[-5:-3]) * 60 + int(stamp[-2:])) * (
            1 if stamp[-6] == "+" else -1
        )
    return (observed + timedelta(minutes=offset)).replace(tzinfo=None).isoformat()


def snapshot(history, *, observed_until, known_at):
    """Resolve knowledge first and event time second. Both cutoffs are inclusive.

    A record is a complete replacement, never a partial update. The caller owns
    the event time and must supply a single authorized identity namespace.
    """
    cutoff = _instant(known_at, "known_at")
    through = _instant(observed_until, "observed_until")
    rows = read_json(history)
    if not isinstance(rows, list):
        raise TableError("Expected a JSON array of revisions.")
    current = {}
    seen = {}
    for i, entry in enumerate(rows, 1):
        if not isinstance(entry, dict):
            raise TableError(f"Invalid history entry {i}.")
        recorded = _instant(entry.get("recorded_at"), f"Entry {i} recorded_at")
        if recorded > cutoff:
            continue
        key = entry.get("id")
        rev = entry.get("revision")
        withdrawn = entry.get("withdrawn", False)
        if (
            not text(key)
            or type(rev) is not int
            or rev < 1
            or type(withdrawn) is not bool
            or set(entry)
            - {"id", "revision", "observed_at", "recorded_at", "withdrawn", "row"}
            or (withdrawn and "row" in entry)
            or (
                not withdrawn
                and (not isinstance(entry.get("row"), dict) or not entry["row"])
            )
        ):
            raise TableError(f"Invalid revision or payload at entry {i}.")
        observed = _instant(entry.get("observed_at"), f"Entry {i} observed_at")
        if observed > recorded:
            raise TableError(f"Entry {i} was recorded before it was observed.")
        fingerprint = (
            recorded,
            observed,
            _local_time(entry, observed),
            withdrawn,
            json.dumps(entry.get("row"), sort_keys=True, allow_nan=False),
        )
        if seen.setdefault((key, rev), fingerprint) != fingerprint:
            raise TableError("Conflicting versions for the same record and revision.")
        if key not in current or rev > current[key][0]:
            current[key] = (rev, observed, entry)
    result = {
        "observed_until": _utc(through),
        "known_at": _utc(cutoff),
        "rows": [],
        "selected": [],
        "withdrawn": [],
    }
    for key, (rev, observed, entry) in sorted(current.items()):
        if observed > through:
            continue
        ref = {
            "id": key,
            "revision": rev,
            "observed_at": _utc(observed),
            "observed_local": _local_time(entry, observed),
            "recorded_at": _utc(_instant(entry["recorded_at"], "recorded_at")),
        }
        if entry.get("withdrawn"):
            result["withdrawn"].append(ref)
        else:
            result["selected"].append(ref)
            result["rows"].append(entry["row"])
    return result


def _check_event_times(rows, refs, field, *, inclusive=False, allow_year=False):
    from .table import _time

    for i, (row, ref) in enumerate(zip(rows, refs), 1):
        stamp = _time(row.get(field), field, i, allow_year=allow_year)
        if inclusive:
            # The total covers the entire final local calendar day.
            try:
                stamp = stamp.replace(hour=0, minute=0, second=0, microsecond=0)
                stamp += timedelta(days=1)
            except OverflowError:
                raise TableError("Inclusive period end is out of range.") from None
        if stamp.isoformat() > ref["observed_local"]:
            raise TableError(
                "A table time is later than its revision's observation time."
            )


def compare_history(
    history,
    farm,
    metric=None,
    *,
    observed_until,
    known_at,
    exposure_history=None,
    **options,
):
    """Apply the same two clocks to both inputs and keep the selected revisions."""
    from .profiles import configure
    from .table import _columns, compare

    if "exposures" in options:
        raise TableError("Supply exposure_history to replay the denominator history.")
    clocks = dict(observed_until=observed_until, known_at=known_at)
    state = snapshot(history, **clocks)
    rows = state.pop("rows")
    rule = configure(
        farm,
        metric,
        options.get("profile"),
        options.get("columns"),
        options.get("period_end"),
        options.get("strict", False),
    )
    if rows:
        names = _columns(rows, rule, rule["columns"])
        _check_event_times(
            rows,
            state["selected"],
            names["end" if rule.get("period") else "at"],
            inclusive=rule.get("period_end") == "inclusive",
            allow_year="year" in rule["names"].get("at", []),
        )
    if exposure_history is not None:
        schedule = snapshot(exposure_history, **clocks)
        options["exposures"] = schedule.pop("rows")
        _check_event_times(options["exposures"], schedule["selected"], "end")
        state["exposure_history"] = schedule
    results = compare(rows, farm, metric, **options) if rows else []
    return {"snapshot": state, "results": results}

"""Local tomato example. Pass one plot and one reporting period."""

import re
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

STAMP = re.compile(
    r"[1-9]\d{3}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?"
    r"(Z|[+-]([01]\d|2[0-3]):[0-5]\d)",
    re.ASCII,
)
# Same whitespace characters as JavaScript String.trim().
BLANK = "\t\n\v\f\r \xa0\u1680\u2028\u2029\u202f\u205f\u3000\ufeff" + "".join(
    map(chr, range(0x2000, 0x200B))
)
CONDITIONS = ("crop", "cycle", "method", "method_version")


def instant(at):
    if isinstance(at, str) and STAMP.fullmatch(at):
        base, zone = at[:19], at[19:].replace("Z", "+00:00")
        if zone.startswith("."):
            zone = zone[:-6].ljust(7, "0") + zone[-6:]
        try:
            return datetime.fromisoformat(base + zone)
        except ValueError:
            pass
    return None


def text(s):
    return isinstance(s, str) and bool(s) and s == s.strip(BLANK)


def whole(n, minimum):
    return (
        type(n) is int or type(n) is float and n.is_integer()
    ) and minimum <= n <= 2**53 - 1


def named(row):
    return (
        isinstance(row, dict) and text(row.get("id")) and whole(row.get("revision"), 1)
    )


def ref(row):
    return f"{row['id']}@{int(row['revision'])}"


def sort_key(value):
    return value.encode("utf-16-be", "surrogatepass")


def by_id(row):
    return sort_key(row["id"]), row["revision"]


def distinct(rows, valid, values):
    """Report every conflict, including ones after the first bad revision."""
    if not isinstance(rows, list):
        return [], True, [], []
    seen, invalid, conflict = {}, set(), set()
    malformed = False
    for row in rows:
        if not named(row) or not valid(row):
            malformed = True
            if named(row):
                invalid.add(ref(row))
            continue
        old = seen.setdefault(ref(row), row)
        if values(row) != values(old):
            conflict.add(ref(row))
    return (
        list(seen.values()),
        malformed,
        sorted(invalid, key=sort_key),
        sorted(conflict, key=sort_key),
    )


def latest(rows):
    current = {}
    for row in rows:
        key = row["id"]
        if key not in current or row["revision"] > current[key]["revision"]:
            current[key] = row
    return list(current.values())


def hold_fruit(reason, evidence=()):
    return {"change": None, "reason": reason, "evidence": list(evidence)}


SERIES = ("plant_set", *CONDITIONS)


def invalid_fields(rows, plot):
    fields = set()
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                fields.add("row")
                continue
            if not text(row.get("id")):
                fields.add("id")
            if not whole(row.get("revision"), 1):
                fields.add("revision")
            if row.get("plot", plot) != plot:
                fields.add("plot")
    return sorted(fields)


def series_hold(reason, rows):
    # Offer only selectors actually present at current revisions.
    choices = set()
    for row in rows:
        key = tuple(row.get(k, "") for k in SERIES)
        if not all(key[-2:]):
            key = key[:-2] + ("", "")
        choices.add(key)
    return {
        **hold_fruit(reason, sorted(map(ref, rows), key=sort_key)),
        "available_series": [
            {k: v for k, v in zip(SERIES, key) if v}
            for key in sorted(choices, key=lambda t: tuple(map(sort_key, t)))
        ],
    }


def review(group, decision, count_ok):
    # Accept one human decision only for the exact current set of candidates.
    fields = {"survey_id", "accepted", "rejected", "resolved_by", "reason"}
    if not isinstance(decision, dict) or set(decision) != fields:
        return None
    accepted = decision["accepted"]
    rejected = decision["rejected"]
    if (
        len(group) < 2
        or not text(decision["survey_id"])
        or decision["reason"] != "duplicate_count"
        or not text(decision["resolved_by"])
        or not text(accepted)
        or not isinstance(rejected, list)
        or not all(map(text, rejected))
    ):
        return None
    refs = {ref(row) for row in group}
    if (
        accepted not in refs
        or len(rejected) != len(group) - 1
        or set(rejected) != refs - {accepted}
    ):
        return None
    for row in group:
        if (
            row.get("survey_id") != decision["survey_id"]
            or not count_ok(row)
            or row["fruit_count"] is None
            or any(
                k not in row or row[k] != group[0].get(k) for k in (*SERIES, "plants")
            )
        ):
            return None
    return {**decision, "rejected": sorted(rejected, key=sort_key)}


NO_REVIEW = object()


def compare_fruit(observations, plot, mode, series, resolution=NO_REVIEW):
    if mode not in ("strict", "compat"):
        return hold_fruit("invalid_mode")
    if series is not None and (
        not isinstance(series, dict)
        or not series
        or any(k not in SERIES or not text(v) for k, v in series.items())
        or ("method" in series) != ("method_version" in series)
    ):
        return hold_fruit("invalid_series")
    fields = invalid_fields(observations, plot)
    if fields or not isinstance(observations, list):
        refs = (
            {ref(r) for r in observations if named(r) and r.get("plot", plot) != plot}
            if fields
            else set()
        )
        return {
            **hold_fruit("invalid_observation", sorted(refs, key=sort_key)),
            **({"invalid_fields": fields} if fields else {}),
        }

    # Resolve revisions before filtering. A correction may move to another series.
    heads = {r["id"]: r["revision"] for r in latest(observations)}
    older = {ref(r) for r in observations if r["revision"] < heads[r["id"]]}
    current = [r for r in observations if r["revision"] == heads[r["id"]]]
    result = select_fruit(current, mode, series or {}, resolution)
    if older:
        result["superseded"] = sorted(older, key=sort_key)
    return result


def select_fruit(observations, mode, series, resolution):
    def valid(r):
        return (
            instant(r.get("at")) is not None
            and text(r.get("plant_set"))
            and whole(r.get("plants"), 1)
            and all(k not in r or text(r[k]) for k in (*CONDITIONS, "survey_id"))
        )

    def count_ok(r):
        return "fruit_count" in r and (
            r["fruit_count"] is None or whole(r["fruit_count"], 0)
        )

    def values(r):
        return (
            instant(r["at"]),
            r.get("survey_id"),
            r["plant_set"],
            r["plants"],
            count_ok(r),
            r.get("fruit_count") if count_ok(r) else None,
            *(r.get(k) for k in CONDITIONS),
        )

    rows, malformed, invalid, conflict = distinct(observations, valid, values)
    if malformed:
        return hold_fruit("invalid_observation", invalid)
    if conflict:
        return hold_fruit("revision_conflict", conflict)

    # Unknown filter fields cannot prove that a row belongs to a different series.
    selected = [
        r for r in rows if all(k not in r or r[k] == v for k, v in series.items())
    ]
    missing = [ref(r) for r in selected if any(k not in r for k in series)]
    if missing:
        return hold_fruit("conditions_missing", sorted(missing, key=sort_key))
    if series and not selected:
        return series_hold("series_not_found", rows)
    surveys = sum("survey_id" in r for r in selected)
    if 0 < surveys < len(selected):
        return hold_fruit(
            "survey_missing",
            sorted((ref(r) for r in selected if "survey_id" not in r), key=sort_key),
        )

    # Group a survey before ordering it. Never break a tie by choosing a record ID.
    groups = {}
    for row in selected:
        at = instant(row["at"])
        groups.setdefault(row.get("survey_id", at), []).append(row)
    timeline = {}
    for group in groups.values():
        last = max(instant(row["at"]) for row in group)
        timeline.setdefault(last, []).extend(group)
    if len({r["plant_set"] for r in selected}) > 1 and (
        len(selected) > 2 or len(timeline) == 1
    ):
        return series_hold("series_required", selected)
    times = sorted(timeline)[-2:]
    applied = None
    if resolution is not NO_REVIEW:
        for t in times:
            applied = review(timeline[t], resolution, count_ok)
            if applied:
                timeline[t] = [r for r in timeline[t] if ref(r) == applied["accepted"]]
                break
        if not applied:
            return hold_fruit(
                "invalid_resolution", sorted(map(ref, selected), key=sort_key)
            )
    pair = [r for t in times for r in sorted(timeline[t], key=by_id)]
    evidence = [ref(r) for r in pair]
    ignored = sorted(
        (ref(r) for r in selected if not count_ok(r) and ref(r) not in evidence),
        key=sort_key,
    )
    result = compare_pair(pair, evidence, len(times), mode, bool(surveys), count_ok)
    if applied:
        result["resolution"] = applied
    if ignored:
        result["ignored_invalid"] = ignored
    return result


def compare_pair(pair, evidence, time_count, mode, surveys, count_ok):
    invalid = [ref(r) for r in pair if not count_ok(r)]
    if invalid:
        return hold_fruit("invalid_observation", sorted(invalid, key=sort_key))
    if len(pair) > time_count:
        return hold_fruit("ambiguous_observation", evidence)
    if len(pair) < 2:
        return hold_fruit("insufficient_history", evidence)
    a, b = pair
    if a["fruit_count"] is None or b["fruit_count"] is None:
        return hold_fruit("observation_missing", evidence)
    absent = [k for k in CONDITIONS if k not in a]
    if (
        any((k in a) != (k in b) for k in CONDITIONS)
        or ("method" in a) != ("method_version" in a)
        or (absent and mode == "strict")
    ):
        return hold_fruit("conditions_missing", evidence)
    if a.get("crop") != b.get("crop"):
        return hold_fruit("crop_changed", evidence)
    if a.get("cycle") != b.get("cycle"):
        return hold_fruit("cycle_changed", evidence)
    if a.get("method") != b.get("method") or a.get("method_version") != b.get(
        "method_version"
    ):
        return hold_fruit("method_changed", evidence)
    if a["plant_set"] != b["plant_set"] or a["plants"] != b["plants"]:
        return hold_fruit("plants_changed", evidence)
    notes = [] if surveys else ["time_only"]
    if absent:
        notes.append("conditions_assumed")
    return {
        "change": int(b["fruit_count"] - a["fruit_count"]),
        "reason": "comparable",
        "evidence": evidence,
        **({"notes": notes} if notes else {}),
    }


def hold_harvest(reason, excluded=()):
    return {
        "confirmed_kg": None,
        "reason": reason,
        "included": [],
        "excluded": list(excluded),
    }


def total_harvest(reports, plot):
    fields = invalid_fields(reports, plot)
    if fields:
        refs = {ref(r) for r in reports if named(r) and r.get("plot", plot) != plot}
        return {
            **hold_harvest("invalid_report", sorted(refs, key=sort_key)),
            "invalid_fields": fields,
        }

    def valid(r):
        return (
            r.get("status") in ("draft", "confirmed")
            and type(r.get("kg")) in (int, float)
            and 0 <= r["kg"] <= 10**9
        )

    rows, malformed, invalid, conflict = distinct(
        reports, valid, lambda r: (r["status"], r["kg"])
    )
    if malformed:
        return hold_harvest("invalid_report", invalid)
    if conflict:
        return hold_harvest("revision_conflict", conflict)
    if not rows:
        return hold_harvest("not_received")
    confirmed = [r for r in rows if r["status"] == "confirmed"]
    used = sorted(latest(confirmed), key=by_id)
    included = {ref(r) for r in used}
    waiting = any(r["status"] == "draft" for r in latest(rows))
    corrected = len(used) < len(confirmed)
    # Round each report to grams using its decimal digits, before adding.
    grams = sum(
        int((Decimal(str(r["kg"])) * 1000).to_integral_value(rounding=ROUND_HALF_UP))
        for r in used
    )
    if grams > 10**12:
        return hold_harvest("invalid_report", sorted(map(ref, rows), key=sort_key))
    rounded = any(0 < r["kg"] < 0.0005 for r in used)
    zero = bool(used) and not grams and not rounded
    reason = "confirmed_zero" if zero else "confirmed"
    notes = []
    if waiting and corrected:
        notes.append("corrected")
    if (waiting or corrected) and zero:
        notes.append("confirmed_zero")
    if rounded:
        notes.append("rounded_to_zero")
    return {
        "confirmed_kg": grams / 1000 if used else None,
        "reason": "draft_excluded" if waiting else "corrected" if corrected else reason,
        "included": [ref(r) for r in used],
        "excluded": [ref(r) for r in sorted(rows, key=by_id) if ref(r) not in included],
        **({"notes": notes} if notes else {}),
    }


ACTIONS = {
    "invalid_mode": "verify_mode",
    "invalid_series": "verify_series",
    "series_required": "select_series",
    "series_not_found": "verify_series",
    "invalid_resolution": "review_resolution",
    "survey_missing": "verify_survey",
    "invalid_observation": "review_observations",
    "insufficient_history": "add_observation",
    "ambiguous_observation": "verify_observation",
    "observation_missing": "check_observation",
    "plants_changed": "recount_same_plants",
    "method_changed": "verify_method",
    "crop_changed": "verify_crop",
    "cycle_changed": "verify_cycle",
    "conditions_missing": "verify_conditions",
    "invalid_report": "review_harvest_reports",
    "not_received": "request_harvest_report",
    "draft_excluded": "confirm_harvest_report",
}


def decide(data):
    mode = data.get("mode", "strict") if isinstance(data, dict) else "strict"
    meta = {"rules": "0.3.0", "mode": mode if mode in ("strict", "compat") else None}
    if not isinstance(data, dict) or not text(data.get("plot")):
        return {
            **meta,
            "plot": None,
            "fruit": hold_fruit("invalid_plot"),
            "harvest": hold_harvest("invalid_plot"),
            "checks": ["specify_plot"],
        }
    series = data.get("series", None)
    fruit = compare_fruit(
        data.get("observations", []),
        data["plot"],
        mode,
        {} if "series" in data and series is None else series,
        data.get("resolution", NO_REVIEW),
    )
    if series is not None and fruit["reason"] not in ("invalid_series", "invalid_mode"):
        meta["series"] = {k: series[k] for k in SERIES if k in series}
    harvest = total_harvest(data.get("harvest_reports", []), data["plot"])
    checks = [
        "review_observations"
        if fruit["reason"] == "revision_conflict"
        else ACTIONS.get(fruit["reason"]),
        "review_harvest_reports"
        if harvest["reason"] == "revision_conflict"
        else ACTIONS.get(harvest["reason"]),
    ]
    return {
        **meta,
        "plot": data["plot"],
        "fruit": fruit,
        "harvest": harvest,
        "checks": [c for c in checks if c],
    }


def aggregate(observations, *, weighting=None):
    """Monthly stem diameter in mm. Supply local months and immutable reading IDs."""

    def hold(reason):
        return {"rules": "0.3.0", "reason": reason, "groups": []}

    if weighting not in ("equal_per_plant", "per_measurement"):
        return hold("invalid_weighting")
    if not isinstance(observations, list) or not observations:
        return hold("invalid_measurement")

    fields = ("house", "cycle", "month", "plant_id", "method", "method_version")
    readings = {}
    conflict = False
    for row in observations:
        if not isinstance(row, dict) or not all(
            text(row.get(k)) for k in ("id", *fields)
        ):
            return hold("invalid_measurement")
        mm = row.get("stem_diameter")
        if (
            row.get("unit") != "mm"
            or type(mm) not in (int, float)
            or not 0 <= mm <= 1e9
            or not re.fullmatch(r"[1-9][0-9]{3}-(0[1-9]|1[0-2])", row["month"])
        ):
            return hold("invalid_measurement")
        values = (*(row[k] for k in fields), mm)
        if readings.setdefault(row["id"], values) != values:
            conflict = True
    if conflict:
        return hold("measurement_conflict")

    # Stable addition order across implementations, independent of delivery order.
    buckets = {}
    protocols = {}
    for key in sorted(readings, key=sort_key):
        house, cycle, month, plant, method, version, mm = readings[key]
        if protocols.setdefault((house, cycle), (method, version)) != (method, version):
            return hold("method_changed")
        buckets.setdefault((house, cycle, month), []).append((key, plant, mm))

    def mean(values):
        total = 0.0
        for x in values:
            total += x
        return total / len(values)

    cohorts = {}
    groups = []
    equal = weighting == "equal_per_plant"
    for key in sorted(buckets, key=lambda t: tuple(map(sort_key, t))):
        house, cycle, month = key
        rows = buckets[key]
        plants = {}
        for _, plant, mm in rows:
            plants.setdefault(plant, []).append(mm)
        if cohorts.setdefault((house, cycle), set(plants)) != set(plants):
            return hold("plants_changed")
        values = [mean(v) for v in plants.values()] if equal else [r[2] for r in rows]
        method, version = protocols[house, cycle]
        groups.append(
            {
                "house": house,
                "cycle": cycle,
                "month": month,
                "method": method,
                "method_version": version,
                "plants": len(plants),
                "readings": len(rows),
                "mean_mm": mean(values),
                "evidence": [r[0] for r in rows],
            }
        )
    return {
        "rules": "0.3.0",
        "reason": "aggregated",
        "groups": groups,
        "definition": {
            "metric": "stem_diameter",
            "unit": "mm",
            "observation_unit": "measurement",
            "aggregation_unit": "plant" if equal else "measurement",
            "weighting": weighting,
            "population": "fixed_sample",
        },
    }

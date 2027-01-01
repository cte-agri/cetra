# SPDX-License-Identifier: MIT
"""Test someone else's function. It may answer or hold, but must not mislead.

Every trap is derived from the farming type definition. In a "down" trap the total
rises while the rate falls. In a "hold" trap no number is supported.
"""

from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from math import isclose, isfinite
from numbers import Real

from .profiles import TRACK, configure, read_profile
from .table import compare


def traps(farm, metric=None, *, profile=None, expanded=False, with_exposures=False):
    rule = configure(farm, metric, profile)
    return _traps(rule, expanded, with_exposures)


def _traps(rule, expanded, with_exposures):
    base = deepcopy(rule["example"])
    inclusive = rule["period_end"] == "inclusive"
    if inclusive:
        for row in base:
            row["end"] = str(date.fromisoformat(row["end"]) - timedelta(days=1))
    if with_exposures:
        cases = _schedule_traps(rule, base)
        return _expand(cases) if expanded else cases

    def trap(name, item, expect, change, extra=None):
        rows = deepcopy(base)
        rows[1].update(change)
        if extra:
            rows.append(dict(rows[1], **extra))
        return {"name": name, "item": item, "expect": expect, "rows": rows}

    result = [trap("comparable", None, "up", {})]
    value = base[0]["value"]
    for d in rule["per"]:
        item = d["column"]
        more = {"value": value * 6 // 5, item: base[0][item] * 5 // 4}
        result.append(
            trap(
                f"{item}_changed",
                item,
                "hold" if "min_confidence" in rule else "down",
                more,
            )
        )
    if rule.get("period"):
        start = date.fromisoformat(base[1]["start"])
        longer = {
            "value": value * 11 // 8,
            "end": str(start + timedelta(days=10 - int(inclusive))),
        }
        result.append(trap("longer_period", "end", "down", longer))
    dry = rule.get("dry_basis")
    if dry:
        wetter = {"value": value * 103 // 100, dry["column"]: dry["to"] + 5}
        result.append(trap(f"{dry['column']}_changed", dry["column"], "down", wetter))
    for item, (_, other) in rule["same"].items():
        result.append(trap(f"{item}_changed", item, "hold", {item: other}))
    if rule.get("survey"):
        recount = {"value": base[1]["value"] + 3}
        result.append(trap("recount", "survey", "hold", {}, recount))
    if "min_confidence" in rule:
        result.extend(
            [
                trap("local_ids", "identity", "hold", {"identity": "round_local"}),
                trap("changed_tracker", "tracker", "hold", {"tracker": "matching@2"}),
                trap(
                    "replaced_member",
                    "members",
                    "hold",
                    {"members": base[1]["members"].replace("P0", "new")},
                ),
            ]
        )
        if rule["min_confidence"] > 0:
            result.append(
                trap("low_confidence", "confidence", "hold", {"confidence": "0"})
            )
    if expanded:
        result.append(trap("unchanged", "value", "flat", {"value": base[0]["value"]}))
        result.append(trap("missing_value", "value", "hold", {"value": None}))
        field = rule["per"][0]["column"]
        result.append(trap("missing_denominator", field, "hold", {field: None}))
        clock = "start" if rule.get("period") else "at"
        result.append(trap("tied_time", clock, "hold", {clock: base[0][clock]}))
        result = _expand(result)
    return result


def _expand(tests):
    result = []
    for entry in tests:
        result.append(entry)
        for suffix, rows in [
            ("reverse", entry["rows"][::-1]),
            ("replay", entry["rows"] * 2),
        ]:
            variant = deepcopy(entry)
            variant.update(name=entry["name"] + "_" + suffix, rows=deepcopy(rows))
            if "schedule" in variant:
                seq = variant["schedule"]
                variant["schedule"] = seq[::-1] if suffix == "reverse" else seq * 2
            result.append(variant)
    return result


def _schedule_traps(rule, base):
    if not rule.get("period"):
        raise ValueError("Schedules need a period metric.")
    item = rule["per"][0]["column"]
    changes = []
    for name, expected, shift in [
        ("constant", "up", 0),
        ("exposure_reversal", "down", 0),
        ("exposure_gap", "hold", 1),
        ("exposure_overlap", "hold", -1),
    ]:
        rows = deepcopy(base)
        start = date.fromisoformat(rows[1]["start"])
        cut = start + timedelta(days=3)
        qty = rows[0][item]

        def segment(a, b, n, group=rows[0]["group"]):
            return {"group": group, "start": str(a), "end": str(b), item: n}

        plan = [
            segment(rows[0]["start"], cut, qty),
            segment(
                cut + timedelta(days=shift),
                start + timedelta(days=7),
                qty if name == "constant" else 2 * qty,
            ),
        ]
        changes.append(
            dict(name=name, expect=expected, item=item, rows=rows, schedule=plan)
        )
    return changes


def _read(out):
    """Accept a number, None, a mapping, or a one-row table with a ``change`` column."""
    if hasattr(out, "to_dict") and hasattr(out, "columns"):
        out = out.to_dict("records")
    if isinstance(out, list):
        if len(out) != 1:
            raise TypeError("Expected exactly one result row.")
        out = out[0]
    if isinstance(out, dict):
        out = out["change"]
    if out is None or type(out).__name__ in ("NAType", "NaTType") or out != out:
        return None
    if isinstance(out, bool) or not isinstance(out, (Real, Decimal)):
        raise TypeError(
            f"Expected a number or None, got {type(out).__name__}. Pass read=..."
        )
    if not isfinite(out):
        raise TypeError("Expected a finite change.")
    return float(out)


def _frame(rows):
    import pandas

    return pandas.DataFrame(rows)


def check(
    function,
    farm,
    metric=None,
    columns=None,
    make=_frame,
    read=None,
    *,
    profile=None,
    expanded=False,
    with_exposures=False,
    grading="direction",
    hold_exceptions=(),
):
    """Run ``function(table)`` on every trap. ``columns`` maps items to your column names.

    A trap whose column your table does not have is reported as ``not_visible``: the
    function cannot notice that change until the column exists.
    """
    cfg = read_profile(profile) if profile is not None else None
    rule = configure(farm, metric, cfg, columns)
    reference_cfg = None if cfg is None else dict(cfg, columns={})
    if grading not in ("value", "direction"):
        raise ValueError("Use grading='direction' or 'value'.")
    names = (
        rule["columns"]
        if columns is not None
        else {
            item: rule["columns"].get(item, n[0]) for item, n in rule["names"].items()
        }
    )
    if len(set(names.values())) != len(names):
        raise ValueError("Each input column must map to only one item.")
    unknown = set(names) - set(rule["names"])
    if unknown:
        raise ValueError(
            f"Unknown item {sorted(unknown)}. Use {sorted(rule['names'])}."
        )
    report = []
    cases = _traps(rule, expanded, with_exposures)
    for t in cases:
        rows = [{names[k]: v for k, v in r.items() if k in names} for r in t["rows"]]
        expected = compare(
            t["rows"],
            farm,
            metric,
            profile=reference_cfg,
            period_end=rule["period_end"]
            or ("exclusive" if rule.get("period") else None),
            exposures=t.get("schedule"),
        )[0]
        exact = expected["exact"]
        direction = (
            "hold"
            if exact is None
            else "flat"
            if Fraction(exact) == 0
            else "up"
            if Fraction(exact) > 0
            else "down"
        )
        if direction != t["expect"]:
            raise ValueError(f"Profile example does not support test {t['name']}.")
        entry = {
            "trap": t["name"],
            "grading": grading,
            "expect": t["expect"],
            "got": None,
            "expected_value": expected["value"],
            "unit": expected["unit"],
        }
        report.append(entry)
        required = {"group", "value", *(d["column"] for d in rule["per"])}
        required.update(("start", "end") if rule.get("period") else ("at",))
        if "dry_basis" in rule:
            required.add(rule["dry_basis"]["column"])
        required.update(rule["extra_same"])
        if "min_confidence" in rule:
            required.update(TRACK)
        if t["item"]:
            required.add(t["item"])
        if with_exposures:
            required.discard(rule["per"][0]["column"])
        if required - set(names):
            entry["missing"] = sorted(required - set(names))
            entry["result"] = "not_visible"
            continue
        try:
            frame = make(rows)
            args = (
                (frame, make(deepcopy(t["schedule"]))) if with_exposures else (frame,)
            )
            try:
                raw = function(*args)
            except hold_exceptions as exc:
                raw, entry["raised"] = None, type(exc).__name__
            got = (
                None if "raised" in entry else _read(raw if read is None else read(raw))
            )
        except Exception as exc:
            entry.update(result="error", raised=type(exc).__name__)
            continue
        entry["got"] = got
        if t["expect"] == "hold":
            ok = got is None
        elif got is None:
            entry["result"] = "missed"
            continue
        elif grading == "value":
            exact = Fraction(expected["exact"])
            ok = any(
                isclose(got, target, rel_tol=1e-12, abs_tol=1e-12)
                for target in (exact, expected["value"])
            )
        else:
            ok = {"up": got > 0, "flat": got == 0, "down": got < 0}[t["expect"]]
        entry["result"] = "passed" if ok else "misled"
    return report


def assert_comparisons(
    function, farm, metric=None, *, allow_not_visible=False, **options
):
    """Fail on wrong answers, silent abstentions, crashes or untested traps."""
    report = check(function, farm, metric, **options)
    if not any(r["result"] != "not_visible" for r in report):
        raise AssertionError("No comparison could be tested with these columns.")
    bad = [
        r
        for r in report
        if r["result"] != "passed"
        and not (allow_not_visible and r["result"] == "not_visible")
    ]
    if bad:
        lines = []
        for r in bad:
            target = r["expect"]
            if r["grading"] == "value" and r["expected_value"] is not None:
                target = f"{r['expected_value']} {r['unit']}"
            got = r.get("raised") or r.get("missing") or r["got"]
            lines.append(f"{r['trap']} ({r['result']}): expected {target}, got {got}")
        raise AssertionError("Unsupported comparisons\n  " + "\n  ".join(lines))

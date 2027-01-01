# SPDX-License-Identifier: MIT
"""Read an ordinary farm table and compare each record with the previous one.

A denominator can reverse the sign of a change, so a missing one holds the answer.
A condition with no column at all is reported under ``assumed`` instead.
"""

import csv
import io
import re
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta
from fractions import Fraction
from pathlib import Path

from ..ordering import calendar_distance, observation_span, ordered_groups
from ..primitives import elapsed_days, rate, show
from .exposure import exposure, index_segments
from .profiles import (
    TableError,
    camera_checks,
    configure,
    member_ids,
    method_issue,
    probability,
    tracking_issues,
)
from .types import definition

_DATE = re.compile(
    r"(\d{4})(?:[-/年](\d{1,2})[-/月](\d{1,2})日?(?:[T ](\d{1,2}):(\d{2})(?::(\d{2}))?)?"
    r"|年?産?)"
)
_NUMBER = re.compile(r"-?(\d+|\d{1,3}(,\d{3})+)(\.\d+)?(e[+-]?\d{1,2})?", re.IGNORECASE)


def _key(name):
    return re.sub(
        r"[\s_()（）\[\]]", "", unicodedata.normalize("NFKC", str(name))
    ).lower()


def _blank(v):
    if v is None or type(v).__name__ in ("NAType", "NaTType"):
        return True
    return not v.strip() if isinstance(v, str) else v != v  # NaN


def _number(v, name, row):
    s = str(v).strip()
    if len(s) > 60 or not _NUMBER.fullmatch(s):
        raise TableError(f"Row {row}, column {name!r}: {v!r} is not a number.")
    return Fraction(s.replace(",", ""))


def _time(v, name, row, *, allow_year=False):
    """Local boundary for periods and the earliest possible time for history."""
    return _time_span(v, name, row, allow_year=allow_year)[0]


def _time_span(v, name, row, *, allow_year=False):
    """Closed bounds at Python datetime resolution. A date has no implied hour."""
    if isinstance(v, date) and not isinstance(v, datetime):
        return (
            datetime.combine(v, datetime.min.time()),
            datetime.combine(v, datetime.max.time()),
        )
    if isinstance(v, datetime) and v.tzinfo is None:
        if getattr(v, "nanosecond", 0):
            raise TableError(
                f"Row {row}, column {name!r}: use microsecond precision or coarser."
            )
        return v, v
    if isinstance(v, datetime):
        s = v.isoformat()
    else:
        s = unicodedata.normalize("NFKC", str(v)).strip()
    m = _DATE.fullmatch(s)
    try:
        if m and (m[2] or allow_year):
            y, mo, d, *clock = m.groups()
            start = datetime(
                int(y), int(mo or 1), int(d or 1), *(int(c or 0) for c in clock)
            )
            if clock[0] is not None:
                return start, start
            last = start.date() if mo else date(start.year, 12, 31)
            return start, datetime.combine(last, datetime.max.time())
    except ValueError:
        pass
    raise TableError(
        f"Row {row}, column {name!r}: {v!r} is not a local date such as 2026-12-07."
    )


def _rows(table):
    if hasattr(table, "to_dict"):
        if not table.columns.is_unique:
            raise TableError("Column names must be unique.")
        return table.to_dict("records")
    if isinstance(table, (str, Path)):
        data = Path(table).read_bytes()
        for encoding in ("utf-8-sig", "cp932"):
            try:
                text = data.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise TableError("Save the CSV as UTF-8 or Shift_JIS.")
        lines = csv.reader(io.StringIO(text, newline=""), strict=True)
        header = next(lines, [])
        if len(set(header)) != len(header):
            raise TableError(f"Two columns share a name: {header}")
        rows = []
        for cells in lines:
            if not any(c.strip() for c in cells):
                continue
            if len(cells) != len(header):
                raise TableError(
                    f"Row {lines.line_num} has {len(cells)} cells, not {len(header)}."
                )
            rows.append(dict(zip(header, cells)))
        return rows
    return [dict(r) for r in table]


def _columns(rows, rule, given, *, require_core=True):
    found = {}
    header = list(dict.fromkeys(k for r in rows for k in r))
    unknown = set(given) - set(rule["names"])
    if unknown:
        raise TableError(
            f"Unknown item {sorted(unknown)}. Use {sorted(rule['names'])}."
        )
    for item, names in rule["names"].items():
        if item in given:
            if given[item] not in header:
                raise TableError(
                    f"No column {given[item]!r} for {item!r}. Found {header}."
                )
            found[item] = given[item]
            continue
        hits = [h for h in header if _key(h) in {_key(n) for n in [item, *names]}]
        if len(hits) > 1:
            raise TableError(
                f"Choose one column for {item!r}: columns={{{item!r}: {hits[0]!r}}}"
            )
        if hits:
            found[item] = hits[0]
    if not require_core:
        return found
    times = ("start", "end") if rule.get("period") else ("at",)
    for item in ("group", *times, "value"):
        if item not in found:
            raise TableError(
                f"Which column is {item!r}? Pass columns={{{item!r}: ...}}. "
                f"Known names are {rule['names'][item]}. Found {header}."
            )
    if len(set(found.values())) != len(found):
        raise TableError("Each input column must map to only one item.")
    return found


def _issue(code, field):
    return {"code": code, "field": field}


def _parse(v, item, rule, name, i):
    discrete = set(rule.get("whole", []))
    moisture = rule.get("dry_basis", {}).get("column")
    if _blank(v):
        value = None
    elif item in ("members", "confidence"):
        try:
            value = member_ids(v) if item == "members" else probability(v)
        except TableError as error:
            raise TableError(f"Row {i}, column {name!r}: {error}") from error
    elif item == "at":
        value = _time_span(v, name, i, allow_year="year" in rule["names"]["at"])
    elif item in ("start", "end"):
        value = _time(v, name, i)
    elif (
        item == "value"
        or item in {d["column"] for d in rule["per"]}
        or (item == rule.get("dry_basis", {}).get("column"))
    ):
        value = _number(v, name, i)
        if value < 0:
            raise TableError(f"Row {i}, column {name!r}: {v!r} is negative.")
        if item in discrete and value.denominator != 1:
            raise TableError(f"Row {i}, column {name!r}: expected a whole count.")
        if item == moisture and value >= 100:
            raise TableError(f"Row {i}, column {name!r}: expected 0 <= moisture < 100.")
    else:
        value = str(v).strip()
    return value


def _load(rows, rule, found, *, midnight_is_exact=False):
    groups = {}
    for i, raw in enumerate(rows, 1):
        r = {}
        for item, name in found.items():
            v = raw.get(name)
            r[item] = _parse(v, item, rule, name, i)
        for item in ("group", "at", "start", "end"):
            if item in found and r[item] is None:
                raise TableError(f"Row {i}, column {found[item]!r} is empty.")
        if rule.get("period"):
            r["when"] = r["_latest"] = r["start"]
        else:
            try:
                r["at"] = observation_span(
                    r["at"], r.pop("time_precision", None), midnight_is_exact
                )
            except ValueError as error:
                raise TableError(f"Row {i}: {error}") from error
            r["when"], r["_latest"] = r["at"]
        if rule.get("period") and r["end"] < r["start"]:
            raise TableError(f"Row {i}: the period ends before it starts.")
        same = groups.setdefault(r["group"], {})
        same[tuple(sorted(r.items()))] = r  # collapse normalized replays
    return groups


def _rate(r, rule, days):
    v = r["value"]
    dry = rule.get("dry_basis")
    if dry and r.get(dry["column"]) is not None:
        v = v * (100 - r[dry["column"]]) / (100 - dry["to"])
    population = Fraction(1)
    for d in rule["per"]:
        population *= r[d["column"]] / d.get("scale", 1)
    return rate(v, population, days)


def _pair(before, after, rule, found, segments, method_problem):
    """Return the change per unit, or every reason why it must wait."""
    period_end, strict = rule["period_end"], rule["strict"]
    issues, assumed = [], []
    if any(r["value"] is None for r in (before, after)):
        issues.append(_issue("value_missing", "value"))
    dry = rule.get("dry_basis")
    for item in [*rule["same"], *([dry["column"]] if dry else [])]:
        if item not in found:
            if item in rule["extra_same"] or (dry and item == dry["column"]):
                issues.append(_issue("condition_missing", item))
            else:
                assumed.append(item)
        elif before[item] is None or after[item] is None:
            issues.append(_issue("condition_missing", item))
        elif item in rule["same"] and before[item] != after[item]:
            issues.append(_issue("condition_changed", item))
    if rule.get("survey"):
        if "survey" not in found:
            assumed.append("survey")
        elif before["survey"] is None or after["survey"] is None:
            issues.append(_issue("condition_missing", "survey"))
    if before["when"] == after["when"]:
        issues.append(_issue("order_unknown", "start" if rule.get("period") else "at"))
    for d in rule["per"]:
        item = d["column"]
        if segments is None and (
            item not in found or not before[item] or not after[item]
        ):
            issues.append(_issue("denominator_missing", item))
    context = {}
    issues.extend(tracking_issues(rule, before, after, context))
    if method_problem:
        if strict:
            issues.append(_issue(method_problem, "method"))
        else:
            assumed.append(
                "camera_conditions"
                if method_problem == "camera_profile_required"
                else "method_registration"
            )
    days = [Fraction(1), Fraction(1)]
    if rule.get("period"):
        # Never use a third period to infer the boundary of this comparison.
        gap = after["start"] - before["end"]
        if period_end is None and (
            gap > timedelta(0) or strict and gap == timedelta(0)
        ):
            issues.append(_issue("end_convention_required", "end"))
        inclusive = period_end == "inclusive"
        extra = timedelta(days=int(inclusive))
        if inclusive and any(
            r[t].time() != datetime.min.time()
            for r in (before, after)
            for t in ("start", "end")
        ):
            issues.append(_issue("calendar_days_required", "end"))
        days = [elapsed_days(r["end"] - r["start"] + extra) for r in (before, after)]
        if min(days) <= 0 and not (period_end is None and gap > timedelta(0)):
            issues.append(_issue("denominator_missing", "end"))
        if gap < extra:
            issues.append(_issue("periods_overlap", "start"))
        if not issues:
            context.update(
                period_end=period_end or "exclusive", duration_days=list(map(str, days))
            )
    if strict:
        issues.extend(_issue("condition_missing", field) for field in assumed)
    if issues:
        return None, issues, assumed, context
    if segments is not None:
        d = rule["per"][0]
        item = d["column"]
        schedule = segments.get(before["group"], [])
        totals = []
        context["exposure_unit"] = {
            "area": "a.day",
            "plants": "plant.day",
            "cows": "cow.day",
        }.get(item, item + ".day")
        context["segments"] = []
        context["static_ignored"] = item in found
        for side, row in zip(("before", "after"), (before, after)):
            try:
                end = row["end"] + extra
            except OverflowError:
                raise TableError("End date exceeds the supported range.") from None
            total, detail = exposure(schedule, row["start"], end)
            if total is None:
                issues.append({**detail, "field": item, "side": side})
            else:
                totals.append(total)
                context["segments"].append({"side": side, "parts": detail})
        if issues:
            return None, issues, assumed, context
        context["exposure_totals"] = list(map(str, totals))
        rates = [
            rate(r["value"] * d.get("scale", 1), total, 1)
            for r, total in zip((before, after), totals)
        ]
    else:
        rates = [_rate(r, rule, dur) for r, dur in zip((before, after), days)]
        context["denominators"] = {
            d["column"]: [str(r[d["column"]]) for r in (before, after)]
            for d in rule["per"]
        }
    if dry:
        context["moisture_pct"] = [str(r[dry["column"]]) for r in (before, after)]
        context["target_moisture_pct"] = dry["to"]
    context["matched_conditions"] = sorted(
        item for item in rule["same"] if item in found
    )
    context["rates"] = list(map(str, rates))
    return rates[1] - rates[0], issues, assumed, context


def _written(rule, lang="en"):
    return rule.get("unit_ja", rule["unit"]) if lang == "ja" else rule["unit"]


def _unit(rule, lang="en"):
    unit = "/".join([_written(rule, lang), *(d[lang] for d in rule["per"])])
    return unit + {"en": "/day", "ja": "/日"}[lang] if rule.get("period") else unit


def _stamp(row):
    dt = row["when"]
    if "at" in row:
        if dt == row["_latest"]:
            return dt.isoformat(" ")
        if dt.date() != row["_latest"].date():
            return f"{dt.year:04d}"
    return str(dt.date()) if dt.time() == datetime.min.time() else dt.isoformat(" ")


def _conflict(bucket, period):
    if len(bucket) == 1:
        return None
    if len({r.get("survey") for r in bucket}) > 1 or (
        not period
        and not bucket[0].get("survey")
        and len({r["at"] for r in bucket}) > 1
    ):
        return _issue("order_unknown", "at")
    field = "start" if period else "survey" if bucket[0].get("survey") else "at"
    return _issue("several_records", field)


def compare(
    table,
    farm,
    metric=None,
    columns=None,
    *,
    period_end=None,
    strict=False,
    profile=None,
    exposures=None,
    midnight_is_exact=False,
):
    """Return adjacent comparisons including holds, retaining exact rate evidence.

    Use period_end='inclusive' for calendar dates including the last day, or
    'exclusive' for half-open intervals. Unknown conditions are explicit.
    """
    rule = configure(farm, metric, profile, columns, period_end, strict)
    if type(midnight_is_exact) is not bool:
        raise TableError("midnight_is_exact must be boolean.")
    segments = None
    if exposures is not None:
        segments = index_segments(
            _rows(exposures), rule, parse_time=_time, parse_number=_number
        )
    rows = _rows(table)
    if not rows:
        raise TableError("The table has no rows.")
    found = _columns(rows, rule, rule["columns"])
    unused = sorted({str(h) for row in rows for h in row if h not in found.values()})
    results = []
    for group, records in sorted(
        _load(rows, rule, found, midnight_is_exact=midnight_is_exact).items()
    ):
        buckets = ordered_groups(records.values())
        pairs = zip(buckets, buckets[1:]) if len(buckets) > 1 else [(buckets[0], None)]
        for a, b in pairs:
            issues = []
            for bucket in (a, b):
                if bucket:
                    conflict = _conflict(bucket, rule.get("period"))
                    if conflict and conflict not in issues:
                        issues.append(conflict)
            if b is None and not issues:
                issues.append(
                    _issue(
                        "insufficient_history", "start" if rule.get("period") else "at"
                    )
                )
            change, raw, assumed, context = None, None, [], {}
            evaluated = not issues
            candidates = a + (b or [])
            incomplete = evaluated and method_issue(rule, candidates)
            if evaluated:
                before, after = a[0], b[0]
                change, issues, assumed, context = _pair(
                    before, after, rule, found, segments, incomplete
                )
                if before["value"] is not None and after["value"] is not None:
                    raw = after["value"] - before["value"]
            coverage = camera_checks(rule, candidates, evaluated, context)
            limits = list(rule.get("limits", []))
            if incomplete:
                limits.append(
                    "camera_conditions_unverified"
                    if incomplete == "camera_profile_required"
                    else incomplete
                )
            timing = {}
            if (
                evaluated
                and not rule.get("period")
                and before["when"].date() == before["_latest"].date()
                and after["when"].date() == after["_latest"].date()
            ):
                timing = calendar_distance(before["when"].date(), after["when"].date())
                if timing["unrecorded_days"]:
                    limits.append("calendar_gap")
            status = "hold" if issues else "conditional" if assumed else "answered"
            if rule.get("survey") and not context.get("tracking", {}).get(
                "matched_count"
            ):
                limits.append("not_matched_entities")
            if rule.get("period"):
                limits.append("assumes_full_period_coverage")
                if segments is None:
                    limits.append("assumes_constant_denominator")
                elif context.get("static_ignored"):
                    limits.append("schedule_overrides_static")
            if change is not None and change != 0 and show(change) == "0":
                limits.append("nonzero_before_rounding")
            results.append(
                {
                    "rules": "cetra.farm/0.1.0-dev.6",
                    "profile": rule["profile_id"],
                    "unused_columns": unused,
                    **timing,
                    **coverage,
                    "farm": farm,
                    "metric": rule["metric"],
                    "group": group,
                    "from": _stamp(a[0]),
                    "to": _stamp((b or a)[-1]),
                    "status": status,
                    "value": None if change is None else float(show(change)),
                    "unit": _unit(rule),
                    "exact": None if change is None else str(change),
                    "reported": None if raw is None or issues else float(show(raw)),
                    "reported_unit": rule["unit"],
                    "reversed": change is not None and change * raw < 0,
                    "basis": context,
                    "reasons": issues,
                    "assumed": assumed,
                    "limits": limits,
                }
            )
    return results


def summarize(results):
    """Count comparison outcomes without returning row values or group names."""
    status = Counter()
    assumptions = Counter()
    blockers = Counter()
    reversed_by_status = Counter()
    for result in results:
        status[result["status"]] += 1
        if result["reversed"]:
            reversed_by_status[result["status"]] += 1
        assumptions.update(set(result["assumed"]))
        blockers.update(
            {issue["code"] + "." + issue["field"] for issue in result["reasons"]}
        )
    return {
        "comparisons": sum(status.values()),
        "status": {key: status[key] for key in ("answered", "conditional", "hold")},
        "reversals": {
            key: reversed_by_status[key] for key in ("answered", "conditional")
        },
        "unverified": dict(sorted(assumptions.items())),
        "blockers": dict(sorted(blockers.items())),
    }


_JA = {
    "method_unregistered": "未登録の計測方法です。原票で方法を確認してください",
    "camera_profile_required": "撮影面・検出器の版・個体追跡の条件を指定してください（--profile greenhouse_camera@1 / orchard_camera@1）",
    "tracking_missing": "追跡に必要な{field}がありません",
    "identity_not_stable": "調査をまたぐ個体IDを確認してください",
    "tracker_unverified": "追跡手法または版が不明・不一致です",
    "low_confidence": "個体対応の信頼度が基準未満です",
    "member_count_mismatch": "個体一覧と対象数が一致しません",
    "members_changed": "追跡対象の個体が入れ替わっています",
    "exposure_gap": "{field}の記録に空白があります",
    "exposure_overlap": "{field}の期間が重複しています",
    "exposure_zero": "{field}の延べ数がゼロです",
    "end_convention_required": "終了日を含むか指定してください",
    "calendar_days_required": "終了日を含める場合は日付だけを入力してください",
    "insufficient_history": "比較する記録がもう1件必要です",
    "several_records": "同じ回の記録が複数あります。採用する記録を決めてください",
    "value_missing": "値が空欄です",
    "condition_missing": "{field}が片方または両方で空欄です",
    "condition_changed": "{field}が前回と違います",
    "denominator_missing": "{field}がないため、1単位あたりを出せません",
    "periods_overlap": "期間が前回と重なっています",
    "order_unknown": "時点が重なり、調査の順序が決まりません",
}
_EN = {
    "method_unregistered": "unregistered counting method, check the source",
    "camera_profile_required": "supply camera view, detector and tracking requirements (--profile greenhouse_camera@1 / orchard_camera@1)",
    "tracking_missing": "tracking requires {field}",
    "identity_not_stable": "stable IDs required",
    "tracker_unverified": "missing or different tracker version",
    "low_confidence": "tracking confidence below threshold",
    "member_count_mismatch": "member count differs from sample size",
    "members_changed": "tracked individuals changed",
    "exposure_gap": "gap in {field} schedule",
    "exposure_overlap": "overlap in {field} schedule",
    "exposure_zero": "zero total exposure for {field}",
    "end_convention_required": "specify whether the period includes the last date",
    "calendar_days_required": "inclusive periods require calendar dates",
    "insufficient_history": "another record is needed",
    "several_records": "several records for one survey, choose which to keep",
    "value_missing": "a value is blank",
    "condition_missing": "{field} is blank on one or both sides",
    "condition_changed": "{field} differs from the previous record",
    "denominator_missing": "{field} is needed for a rate",
    "periods_overlap": "the periods overlap",
    "order_unknown": "survey times overlap",
}


def explain(result, lang="en"):
    """One line a grower can read. Japanese or English."""
    ja = lang == "ja"
    rule = definition(result["farm"], result["metric"])

    def name(item):
        if item == "method_registration":
            return "計測方法の登録" if ja else "method registration"
        if item == "camera_conditions":
            return "撮影・追跡条件" if ja else "camera and tracking requirements"
        names = rule["names"].get(item, [item])
        return next((n for n in names if not n.isascii()), item) if ja else item

    head = f"{result['group']} {result['from']} → {result['to']}: "
    if result["status"] == "hold":
        text = _JA if ja else _EN
        why = [
            text[i["code"]].format(field=name(i["field"]))
            + (f" [{i['start']} → {i['end']})" if "start" in i else "")
            for i in result["reasons"]
        ]
        line = (
            head + ("保留。" if ja else "On hold. ") + ("、" if ja else "; ").join(why)
        )
    else:
        if result["status"] == "conditional":
            head += "条件付き " if ja else "Conditional "
        line = f"{head}{result['value']:+g} {_unit(rule, 'ja' if ja else 'en')}"
        line += (
            f"（記録の差 {result['reported']:+g} {_written(rule, 'ja')}）"
            if ja
            else f" (written numbers {result['reported']:+g} {rule['unit']})"
        )
        if "nonzero_before_rounding" in result["limits"]:
            line += f" [{result['exact']}]"
        if result["reversed"]:
            line += " ※合計とは増減が逆" if ja else " [opposite to the total]"
    if result["assumed"] and result["status"] != "hold":
        items = (
            "、".join(map(name, result["assumed"]))
            if ja
            else ", ".join(result["assumed"])
        )
        line += f"［未確認: {items}］" if ja else f" [not recorded: {items}]"
    if result.get("unrecorded_days"):
        days = result["unrecorded_days"]
        line += (
            f"［間に記録のない日が{days}日］"
            if ja
            else f" [{days} intervening dates without records]"
        )
    return line

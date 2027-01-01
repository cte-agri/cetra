# SPDX-License-Identifier: MIT
"""Compare recorded evidence when no per-plant or per-area denominator is known.

Use explicit site allocations and sample weights only. A missing amount is never an observed zero.
"""

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from datetime import date
from fractions import Fraction

from ..ordering import calendar_distance
from ..primitives import text
from .day_checks import _decimal, apply_days, day_plan, scale_warning, write_field_page
from .diagnostics import diagnose_reports, map_reports
from .intake import KG, positive, prepare
from .profiles import TableError
from .resolutions import record_form, resolve, work_candidate
from .review import score_reviews, write_private, write_review
from .table import _blank, _number

QUESTIONS = ("mean_direction", "pooled_mean_direction", "mass_delta", "mass_direction")
NEXT = {
    "day_unconfirmed": "Recheck the source of the total for this recorded day.",
    "work_unresolved": "Check if this work is already covered by a reported weight.",
    "survey_unresolved": "Check for repeated readings or separate samples.",
    "allocation_missing": "Provide site membership and complete measured allocations.",
    "scope_overlap": "Resolve potentially overlapping joint and site records for this day.",
    "sample_count_missing": "Supply a positive integer sample count for each included mean.",
    "disjoint_unconfirmed": "Confirm that each sample is counted once, or choose a survey.",
    "scope_changed": "Use one fixed reporting scope.",
    "joint_unallocated": "Obtain site allocations or explicitly ask about the joint report.",
    "not_reported_mean": "Separate individual readings from reported means.",
    "not_independent": "Resolve totals, details and overlaps into independent lines.",
    "definition_changed": "Match the metric version, unit, method and position.",
    "definition_missing": "Confirm the metric version and unit.",
    "cycle_changed": "Match the crop cycle for all lines or separate the groups.",
    "stage_changed": "Separate harvest stages before comparing.",
    "unsupported_unit": "Supply a verified conversion to g, kg or t.",
    "value_invalid": "Check the numeric value and the sign of weights.",
    "value_missing": "Supply the missing observation or amount.",
    "direction_uncertain": "Resolve which reports to compare or provide the missing amounts.",
}


def _verified(lines):
    return lines[0].get("_day_check", {}).get("decision", {}).get("kind") == "total"


def _amounts(lines, mean, problems, pooled):
    if _verified(lines):
        total = Fraction(lines[0]["_day_check"]["decision"]["kg"])
        return total, total
    values = []
    missing = False
    for line in lines:
        if _blank(line["value"]):
            if (
                not mean
                and not _blank(line["unit"])
                and (not text(line["unit"]) or line["unit"] not in KG)
            ):
                problems.append("unsupported_unit")
            missing = True
            continue
        try:
            n = _number(line["value"], "value", 0)
            if not mean and n < 0:
                raise TableError("Negative weight.")
        except TableError:
            problems.append("value_invalid")
            continue
        if mean:
            values.append(n)
        elif text(line["unit"]) and line["unit"] in KG:
            values.append(n * KG[line["unit"]])
        else:
            problems.append("unsupported_unit")
    if pooled:
        weights = [positive(r.get("sample_count")) for r in lines]
        if None in weights:
            problems.append("sample_count_missing")
        if len(lines) > 1 and any(r.get("disjoint") != "yes" for r in lines):
            problems.append("disjoint_unconfirmed")
        if problems or missing:
            return None, None
        avg = sum(v * n for v, n in zip(values, weights)) / sum(weights)
        return avg, avg
    if mean:
        return (min(values), max(values)) if values and not missing else (None, None)
    total = sum(values, Fraction())
    return total, None if missing else total


def _definition(lines, mean, joint, problems, limits):
    scopes = {r["scope"] for r in lines}
    if len(scopes) != 1:
        problems.append("scope_changed")
    if "joint" in scopes:
        limits.append("not_site_allocated")
        if not joint:
            problems.append("joint_unallocated")
    if mean:
        limits.extend(["reported_means_only", "not_pooled_or_matched"])
        if any(not text(r["mode"]) or r["mode"] != "reported_mean" for r in lines):
            problems.append("not_reported_mean")
        for name in ("version", "unit", "method", "position"):
            fields = [r.get(name) for r in lines]
            if name in ("method", "position") and all(_blank(v) for v in fields):
                limits.append(name + "_unknown")
            elif not all(text(v) for v in fields):
                problems.append("definition_missing")
            elif len(set(fields)) != 1:
                problems.append("definition_changed")
    else:
        limits.extend(["recorded_lines_only", "not_yield_or_rate"])
        if any(
            not text(r["role"])
            or r["role"] != "independent"
            and not (
                r["role"] in ("unreported", "work")
                and _blank(r["value"])
                and _blank(r["unit"])
            )
            for r in lines
        ):
            problems.append("not_independent")
        cycles = [r.get("cycle") for r in lines]
        if any(not _blank(v) for v in cycles) and (
            not all(text(v) for v in cycles) or len(set(cycles)) != 1
        ):
            problems.append("cycle_changed")
        stages = [r["stage"] for r in lines]
        if all(_blank(v) or v == "unknown" for v in stages):
            limits.append("stage_unknown")
        elif not all(text(v) for v in stages) or len(set(stages)) != 1:
            problems.append("stage_changed")


def _direction(lo, hi):
    if lo is not None and lo > 0:
        return "increased"
    if hi is not None and hi < 0:
        return "decreased"
    if lo == hi == 0:
        return "unchanged"
    return None


def _witnesses(before, after):
    """Two actual pairs bound every possible difference. Never select one as fact."""
    x, y = [
        [(_number(r["value"], "value", 0), r["_ref"]) for r in side]
        for side in (before, after)
    ]
    low_x, high_x, low_y, high_y = min(x), max(x), min(y), max(y)

    def pair(a, b):
        change = b[0] - a[0]
        return {
            "before": a[1],
            "after": b[1],
            "delta": str(change),
            "direction": _direction(change, change),
        }

    def scope(flags):
        return "always" if all(flags) else "sometimes" if any(flags) else "never"

    return {
        "minimum": pair(high_x, low_y),
        "maximum": pair(low_x, high_y),
        "resolve_before_only": scope(
            [_direction(low_y[0] - v, high_y[0] - v) for v, _ in x]
        ),
        "resolve_after_only": scope(
            [_direction(v - high_x[0], v - low_x[0]) for v, _ in y]
        ),
    }


def _scale_checks(checks, start, end, x, u, adjacent):
    """Flag fivefold discrepancies. Never change or replace a weight."""
    warnings = []
    for check in checks:
        decision = check["decision"]
        if decision["kind"] != "total":
            continue
        total = Fraction(decision["kg"])
        references = [("subtotal", Fraction(check["subtotal"]))]
        if adjacent:
            references.append((end, u) if check["day"] == start else (start, x))
        for reference, amount in references:
            if scale_warning(total, amount):
                warnings.append(
                    {
                        "day": check["day"],
                        "reference": reference,
                        "reference_kg": _decimal(amount),
                    }
                )
    return warnings


def _pair(question, group, metric, start, end, days, joint, bounds, site):
    pooled = question == "pooled_mean_direction"
    mean = pooled or question == "mean_direction"
    before, after = days[start], days[end]
    lines = before + after
    problems, limits, assumptions = [], ["adjacent_recorded_days"], []
    timing = calendar_distance(date.fromisoformat(start), date.fromisoformat(end))
    elapsed = timing["elapsed_days"]
    if elapsed > 1:
        limits.append("calendar_gap")
    _definition(lines, mean, joint, problems, limits)
    if any(r.get("_unallocated") for r in lines):
        problems.append("allocation_missing")
    if site is not None and any(
        len({r.get("_source_group") for r in side}) > 1 for side in (before, after)
    ):
        problems.append("scope_overlap")
    if pooled:
        limits.remove("not_pooled_or_matched")
        limits.append("not_matched_entities")
    decisions = [r["_resolution"] for r in lines if "_resolution" in r]
    checks = [day[0]["_day_check"] for day in (before, after) if "_day_check" in day[0]]
    if any(check["decision"]["kind"] == "unknown" for check in checks):
        problems.append("day_unconfirmed")
    if any(_verified(day) for day in (before, after)):
        limits.append("verified_daily_total")
        limits.remove("recorded_lines_only")
    incomplete = [r for day in (before, after) if not _verified(day) for r in day]
    if mean:
        if any(d["decision"]["kind"] == "unknown" for d in decisions):
            problems.append("survey_unresolved")
    elif any(
        work_candidate(r) and not r.get("_independent_missing") for r in incomplete
    ):
        problems.append("work_unresolved")
    if decisions:
        limits.append("human_record_check")
    x, y = _amounts(before, mean, problems, pooled)
    u, v = _amounts(after, mean, problems, pooled)
    partial = any(_blank(r["value"]) for r in incomplete)
    if partial and (mean or not bounds):
        problems.append("value_missing")
    lo = hi = direction = exact = None
    if not problems:
        if partial:
            assumptions.append("missing_lines_add_nonnegative_mass")
            limits.append("magnitude_unknown")
        lo = None if y is None else u - y
        hi = None if v is None else v - x
        direction = _direction(lo, hi)
        if lo is not None and lo == hi:
            exact = str(lo)
        if direction is None:
            problems.append("direction_uncertain")
            if partial:
                problems.append("value_missing")
    elif partial:
        problems.append("value_missing")
    problems = sorted(set(problems))
    warnings = _scale_checks(
        checks, start, end, x, u, elapsed == 1 and not problems and not partial
    )
    if warnings:
        limits.append("recheck_total_scale")
    zero_work = [
        day
        for day, rows in ((start, before), (end, after))
        if _verified(rows)
        and not Fraction(rows[0]["_day_check"]["decision"]["kg"])
        and any(r["role"] == "work" for r in rows)
    ]
    if zero_work:
        limits.append("recheck_zero_work")
    # Bind a human reference answer to the exact inputs and question, never to
    # our prediction. A correction invalidates a stale label even at equal value.
    fingerprint = json.dumps(
        [question, joint, bounds, site, sorted(lines, key=lambda r: r["_ref"])],
        sort_keys=True,
        ensure_ascii=False,
        default=str,
        separators=(",", ":"),
    )
    return {
        "rules": "cetra.reports/0.1.0-dev.10",
        "case": hashlib.sha256(fingerprint.encode()).hexdigest(),
        "question": question,
        "group": group,
        "metric": metric,
        "from": start,
        "to": end,
        **timing,
        "status": "hold" if problems else "conditional" if assumptions else "answered",
        "value": exact if question == "mass_delta" else direction,
        "direction": direction,
        "exact_delta": exact,
        "delta_unit": (
            "kg"
            if not mean
            else None
            if "definition_changed" in problems or "definition_missing" in problems
            else before[0]["unit"]
        ),
        "possible_delta": {
            k: str(n) if n is not None else None for k, n in (("min", lo), ("max", hi))
        },
        "basis": {
            **(
                {"candidate_pairs": _witnesses(before, after)}
                if question == "mean_direction" and problems == ["direction_uncertain"]
                else {}
            ),
            **({"day_checks": checks} if checks else {}),
            **({"zero_work_days": zero_work} if zero_work else {}),
            **({"scale_checks": warnings} if warnings else {}),
            "mode": "verified_day_or_lines"
            if "verified_daily_total" in limits
            else "weighted_by_sample_count"
            if pooled
            else "all_candidate_pairs"
            if mean
            else "sum_independent_lines",
            "revisions": sorted(r["_ref"] for r in lines),
            "record_checks": decisions,
            "duplicates": sorted(d for r in lines for d in r.get("_duplicates", [])),
            "choices": [r["_choice"] for r in lines if "_choice" in r],
            "sample_counts": {r["_ref"]: positive(r.get("sample_count")) for r in lines}
            if mean
            else {},
            "site": site,
            "allocations": {
                r["_ref"]: r["_allocation"][site] for r in lines if "_allocation" in r
            },
            "scope": sorted({r["scope"] for r in lines}),
            "missing_values": {
                k: sum(_blank(r["value"]) for r in block)
                for k, block in (("before", before), ("after", after))
            },
            "unit_conversions": {}
            if mean
            else {
                unit: str(KG[unit])
                for unit in sorted(KG)
                if any(text(r["unit"]) and r["unit"] == unit for r in lines)
            },
        },
        "evidence": {
            key: sorted(r["id"] for r in block)
            for key, block in (("before", before), ("after", after))
        },
        "limits": limits,
        "assumed": assumptions,
        "reasons": problems,
        "next": [NEXT[p] for p in problems],
    }


def compare_reports(
    table,
    question,
    *,
    joint=False,
    bounds=False,
    site=None,
    allocations=None,
    selections=None,
    columns=None,
    daily_kg=False,
    resolutions=None,
    day_review=None,
):
    """Compare adjacent reported days within each group and metric, never across gaps in data quality."""
    groups, excluded, states = _prepare(
        table, question, joint, bounds, site, allocations, selections, columns, daily_kg
    )
    if resolutions is not None:
        _check_options(site, selections, daily_kg)
        resolve(groups, question, resolutions, excluded)
    if day_review is not None:
        _check_options(site, selections, daily_kg)
        if not question.startswith("mass_"):
            raise TableError("Day totals only apply to a mass question.")
        apply_days(groups, joint, day_review)
    results = _pairs(groups, question, joint, bounds, site)
    if daily_kg:
        for result in results:
            result["limits"].append("caller_declared_single_site_daily_kg")
    return {
        "question": question,
        "options": {
            "joint": joint,
            "bounds": bounds,
            "site": site,
            "daily_kg": daily_kg,
        },
        "series": len(groups),
        "current_values": states,
        "excluded_rows": excluded,
        "single_day_series": sum(len(days) == 1 for days in groups.values()),
        "results": results,
    }


def _check_options(site, selections, daily_kg):
    if site is not None or selections is not None or daily_kg:
        raise TableError(
            "Use checks on original reports without site projection, daily kg or selections."
        )


def resolution_form(table, question, *, joint=False, columns=None):
    """Return a private work list and aggregate impact counts, before any decisions."""
    if question == "mass_direction":
        raise TableError("Rank exact weight comparisons with mass_delta.")
    groups, _, _ = _prepare(
        table, question, joint, False, None, None, None, columns, False
    )
    results = _pairs(groups, question, joint, False, None)
    return record_form(groups, question, results, _pair, joint)


def _field_context(sheet, groups, results):
    """Private display hints only. Keep other days out of the decision sheet and summary."""
    index = {(t["group"], t["day"]): i for i, t in enumerate(sheet["tasks"])}
    context = [{"gaps": [], "peers": []} for _ in index]
    for result in results:
        group = result["group"]
        start, end = result["from"], result["to"]
        for day, peer in ((start, end), (end, start)):
            if (group, day) not in index:
                continue
            hints = context[index[group, day]]
            if result["unrecorded_days"]:
                hints["gaps"].append({"day": peer, "days": result["unrecorded_days"]})
            if not set(result["reasons"]) - {"value_missing", "work_unresolved"}:
                if (group, peer) in index:
                    hints["peers"].append(
                        {
                            "day": peer,
                            "index": index[group, peer],
                            "elapsed": result["elapsed_days"],
                        }
                    )
                else:
                    lines = groups[group, "mass"][peer]
                    problems = []
                    _, total = _amounts(lines, False, problems, False)
                    if not problems and total is not None:
                        hints["peers"].append(
                            {
                                "day": peer,
                                "kg": _decimal(total),
                                "elapsed": result["elapsed_days"],
                            }
                        )
    return context


def harvest_plan(
    table,
    *,
    budget=5,
    joint=False,
    columns=None,
    resolutions=None,
    day_review=None,
    field_sheet=None,
):
    """Return a private day sheet, aggregate counts and zero-based comparison dependencies."""
    groups, excluded, _ = _prepare(
        table, "mass_delta", joint, False, None, None, None, columns, False
    )
    if resolutions is not None:
        resolve(groups, "mass_delta", resolutions, excluded)
    results = _pairs(groups, "mass_delta", joint, False, None)
    spans = []
    plan = day_plan(groups, joint, results, budget, day_review, edge_days=spans)
    if field_sheet is not None:
        write_field_page(
            field_sheet,
            *plan,
            edge_days=spans,
            context=_field_context(plan[0], groups, results),
        )
    return plan


def _prepare(
    table, question, joint, bounds, site, allocations, selections, columns, daily_kg
):
    if question not in QUESTIONS or type(joint) is not bool or type(bounds) is not bool:
        raise TableError("Select a report question and boolean options.")
    if bounds and question != "mass_direction":
        raise TableError("Only mass_direction accepts nonnegative missing-mass bounds.")
    if joint and site is not None:
        raise TableError("Choose either a joint group or a single site.")
    if (
        type(daily_kg) is not bool
        or daily_kg
        and (joint or allocations is not None or selections is not None or bounds)
    ):
        raise TableError(
            "Daily kg accepts only a single-site total without imputation, allocation or survey choices."
        )
    groups, excluded, states = prepare(
        map_reports(table, question, columns, daily_kg=daily_kg),
        question in ("mean_direction", "pooled_mean_direction"),
        site=site,
        allocations=allocations,
        selections=selections,
    )
    return groups, excluded, states


def _pairs(groups, question, joint, bounds, site):
    results = []
    for (group, metric), days in sorted(groups.items()):
        dates = sorted(days)
        for start, end in zip(dates, dates[1:]):  # noqa: RUF007 - Python 3.9
            results.append(
                _pair(question, group, metric, start, end, days, joint, bounds, site)
            )
    return results


def summarize_reports(report):
    """Safe counts only. A one-day series is not a failed comparison."""
    results = report["results"]
    statuses = Counter(r["status"] for r in results)
    reasons = Counter(p for r in results for p in r["reasons"])
    combinations = Counter("+".join(r["reasons"]) for r in results if r["reasons"])
    limits = Counter(p for r in results if r["status"] != "hold" for p in r["limits"])
    return {
        "question": report["question"],
        "series": report["series"],
        "excluded_rows": report["excluded_rows"],
        "single_day_series": report["single_day_series"],
        "pairs": len(results),
        "status": {k: statuses[k] for k in ("answered", "conditional", "hold")},
        "percent": {
            k: round(100 * statuses[k] / len(results), 2) if results else None
            for k in ("answered", "conditional", "hold")
        },
        "blockers": dict(sorted(reasons.items())),
        "hold_combinations": dict(sorted(combinations.items())),
        "answer_limits": dict(sorted(limits.items())),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("--question", choices=QUESTIONS, required=True)
    parser.add_argument(
        "--joint",
        action="store_true",
        help="Allow the joint reporting group only, never allocate to a site",
    )
    parser.add_argument(
        "--bounds",
        action="store_true",
        help="Assume missing independent weights are nonnegative",
    )
    parser.add_argument(
        "--summary", action="store_true", help="Counts only, no identifiers or values"
    )
    parser.add_argument("--site", help="Select a site using only reconciled quantities")
    parser.add_argument("--allocations", help="CSV with ref, site, unit, value")
    parser.add_argument("--selections", help="JSON decisions for same-day surveys")
    parser.add_argument("--column", action="append", default=[], metavar="FIELD=HEADER")
    parser.add_argument(
        "--resolutions",
        metavar="FILE",
        help="Apply a locally reviewed record check sheet",
    )
    parser.add_argument(
        "--day-review", metavar="FILE", help="Use a completed offline harvest day check"
    )
    parser.add_argument(
        "--budget",
        type=int,
        help="Total days to attempt, including checked and unavailable days (default 5)",
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--field-sheet",
        metavar="FILE",
        help="Create a private offline HTML harvest checklist",
    )
    action.add_argument(
        "--plan-days",
        action="store_true",
        help="Print aggregate harvest check potential only",
    )
    action.add_argument(
        "--resolution-template",
        metavar="FILE",
        help="Write private source or survey checks, sorted by impact",
    )
    action.add_argument(
        "--diagnose",
        action="store_true",
        help="Show missing fields and the most frequent blockers",
    )
    action.add_argument(
        "--review-template",
        metavar="FILE",
        help="Create a private blank JSON form without predictions",
    )
    action.add_argument(
        "--score", metavar="FILE", help="Score independent local labels"
    )
    parser.add_argument(
        "--carry", help="Carry unchanged labels into a new --review-template"
    )
    parser.add_argument(
        "--daily-kg",
        action="store_true",
        help="Declare exactly one kg total per single site and recorded day",
    )
    args = parser.parse_args()
    if args.carry and not args.review_template:
        parser.error("--carry requires --review-template.")
    if any("=" not in item for item in args.column):
        parser.error("Use --column FIELD=HEADER.")
    columns = dict(item.split("=", 1) for item in args.column)
    if len(columns) != len(args.column):
        parser.error("Pass each field once.")
    options = {
        "columns": columns,
        "daily_kg": args.daily_kg,
        "joint": args.joint,
        "bounds": args.bounds,
        "site": args.site,
        "allocations": args.allocations,
        "selections": args.selections,
        "resolutions": args.resolutions,
        "day_review": args.day_review,
    }

    def emit(item):
        print(json.dumps(item, indent=2, ensure_ascii=False))

    try:
        if args.field_sheet or args.plan_days:
            _check_options(args.site, args.selections, args.daily_kg)
            if (
                args.question != "mass_delta"
                or args.bounds
                or args.allocations is not None
            ):
                raise TableError(
                    "Plan from original mass_delta records, optionally with source resolutions or day checks."
                )
            _, stats, _ = harvest_plan(
                args.file,
                budget=5 if args.budget is None else args.budget,
                columns=columns,
                joint=args.joint,
                resolutions=args.resolutions,
                day_review=args.day_review,
                field_sheet=args.field_sheet,
            )
            emit(stats)
            return 0
        if (
            args.budget is not None
            or args.resolution_template
            and args.day_review is not None
        ):
            raise TableError(
                "Use --budget with --field-sheet or --plan-days and keep the two checks separate."
            )
        if args.resolution_template:
            _check_options(args.site, args.selections, args.daily_kg)
            if (
                args.resolutions is not None
                or args.allocations is not None
                or args.bounds
            ):
                raise TableError("Create checks from original reports only.")
            sheet, stats = resolution_form(
                args.file, args.question, columns=columns, joint=args.joint
            )
            write_private(sheet, args.resolution_template)
            emit(stats)
            return 0
        if args.diagnose:
            diag = diagnose_reports(args.file, args.question, **options)
            emit(diag)
            if diag.get("error"):
                return 2
            info = diag["comparisons"]
        else:
            report = compare_reports(args.file, args.question, **options)
            if args.review_template:
                stats = write_review(report, args.review_template, previous=args.carry)
                emit(stats)
                return 0 if report["results"] else 1
            if args.score:
                score = score_reviews(report, args.score, details=not args.summary)
                emit(score)
                return (
                    0
                    if score["labeled"]
                    and not score["unlabeled"]
                    and not score["errors"]
                    else 1
                )
            info = summarize_reports(report)
            emit(info if args.summary else report)
    except (OSError, ValueError, csv.Error) as exc:
        print(
            "Check input and options locally."
            if args.summary or args.diagnose
            else exc,
            file=sys.stderr,
        )
        return 2
    return 0 if info["pairs"] and info["status"]["answered"] == info["pairs"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

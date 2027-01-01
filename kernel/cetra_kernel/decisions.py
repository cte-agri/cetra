# SPDX-License-Identifier: MIT
"""Apply one requested question to an already validated snapshot."""

from collections import defaultdict
from fractions import Fraction

from .catalog import versioned
from .components import bounds, require_part, require_partition
from .ordering import precedes
from .primitives import (
    INVALID,
    MISSING,
    QUESTIONS,
    REVIEW,
    RULES,
    SELECT,
    Stop,
    elapsed_days,
    mean,
    micros,
    need,
    period,
    rate,
    show,
    text,
)

# Stable next steps are independent of the more granular reason vocabulary.
_ACTIONS = {
    INVALID: "correct_input",
    SELECT: "select_target",
    REVIEW: "review_evidence",
    MISSING: "supply_evidence",
}


class Decision:
    def __init__(self, question):
        self.basis = {}
        self.limits = []
        self.refs = []
        self.out = {
            "schema": "cetra.kernel.result/1",
            "rules": RULES,
            "question": question if text(question) else None,
            "value": None,
            "unit": None,
            "evidence": self.refs,
            "basis": self.basis,
            "limits": self.limits,
            "checks": [],
        }

    def hold(self, *issues):
        rank = [INVALID, SELECT, REVIEW, MISSING]
        ordered = sorted(issues, key=lambda e: rank.index(e.issue["status"]))
        first = ordered[0].issue
        self.out.update(status=first["status"], reason=first["reason"])
        for issue in ordered:
            i = issue.issue
            check = {
                "code": i["reason"],
                "action": _ACTIONS[i["status"]],
                "field": i["field"],
                "refs": i["refs"] or self.refs[:],
            }
            if check not in self.out["checks"]:
                self.out["checks"].append(check)
        if not self.refs:
            self.refs.extend(first["refs"])
        return self.out

    def answer(self, value, unit, reason):
        value = Fraction(value)
        self.basis["exact"] = str(value)
        shown = show(value)
        if unit == "mm" and "." not in shown:
            shown += ".0"
        if Fraction(shown) != value:
            self.limits.append("rounded_for_display")
            if Fraction(shown) == 0:
                self.limits.append("nonzero_before_rounding")
        self.out.update(value=shown, unit=unit, status="answered", reason=reason)
        return self.out

    def run(self, records, question, pair, window):
        need(question in QUESTIONS, "unknown_question", "question")
        roots = [r for k, r in sorted(records.items()) if "part_of" not in r]
        if question == "time_mean":
            need(pair is None, "unexpected_pair", "pair")
            return self.time_mean(roots, records, window)
        need(window is None, "unexpected_window", "window")
        if pair is not None:
            need(
                isinstance(pair, (tuple, list))
                and len(pair) == 2
                and all(map(text, pair))
                and pair[0] != pair[1],
                "invalid_pair",
                "pair",
            )
            roots = [r for r in roots if r["ref"] in pair]
            need(len(roots) == 2, "pair_not_found", "pair", SELECT)
        self.refs.extend(r["ref"] for r in roots)
        need(len(roots) <= 2, "pair_required", "pair", SELECT)
        need(len(roots) == 2, "insufficient_history", "observations", MISSING)
        need(all(r["when"] for r in roots), "time_missing", "time", MISSING)
        kinds = {r["when"][0] for r in roots}
        need(len(kinds) == 1, "mixed_time_precision", "time", REVIEW)
        if "day" in kinds:
            zones = [r["when"][2] for r in roots]
            need(all(zones), "zone_missing", "time.zone", MISSING)
            need(zones[0] == zones[1], "different_zones", "time.zone", REVIEW)
        a, b = sorted(roots, key=lambda r: r["when"][1])
        self.refs[:] = [a["ref"], b["ref"]]
        if "interval" in kinds:
            need(precedes(a["when"][2], b["when"][1], exclusive=True), "order_uncertain", "time", REVIEW)
        else:
            need(precedes(a["when"][1], b["when"][1]), "order_uncertain", "time", REVIEW)
        self.basis.update(
            times=[a["time"], b["time"]],
            mapping=[a["mapping"], b["mapping"]],
            metric=a["metric"],
            statistic=a["statistic"],
            over=a["over"],
            original_units=[a["unit"], b["unit"]],
        )
        need(a["metric"] == b["metric"], "metric_changed", "metric", REVIEW)
        need(a["canonical"] == b["canonical"], "unit_changed", "unit", REVIEW)
        need(
            (a["over"], a["statistic"]) == (b["over"], b["statistic"]),
            "statistic_changed",
            "statistic",
            REVIEW,
        )
        need(
            not any("missing_reason" in r for r in roots),
            "measurement_missing",
            "value",
            MISSING,
        )
        unit = a["canonical"]
        profile = a["profile"]
        additive = profile["kind"] in ("count", "amount")
        self.basis["profile"] = profile
        self.limits.extend(profile["limits"])
        if "interval" in kinds and additive:
            days = [elapsed_days(r["when"][2] - r["when"][1]) for r in (a, b)]
            self.basis["duration_days"] = list(map(str, days))
            if days[0] != days[1]:
                self.limits.append("unequal_durations")
            if question != "sample_rate_delta":
                self.limits.append("not_a_daily_rate")
        members_a, members_b = a["members"], b["members"]
        local_ids = any(
            r.get("sample", {}).get("identity") == "round_local" for r in roots
        )
        membership = (
            "unknown"
            if local_ids or not members_a or not members_b
            else "same"
            if members_a == members_b
            else "expanded"
            if members_a < members_b
            else "changed"
        )
        method = (
            "unknown"
            if not a.get("method") or not b.get("method")
            else "same"
            if a["method"] == b["method"]
            else "changed"
        )
        self.basis.update(
            membership=membership, method=method, sample_sizes=[a["n"], b["n"]]
        )
        children = [
            r for k, r in sorted(records.items()) if r.get("part_of") in self.refs
        ]
        self.refs.extend(c["ref"] for c in children)
        parts = defaultdict(list)
        for c in children:
            parent = records[c["part_of"]]
            require_part(c, parent)
            parts[parent["ref"]].append(c)
        for group in parts.values():
            require_partition(group, records[group[0]["part_of"]])
        self.basis["sources"] = [
            {
                k: records[ref][k]
                for k in ("ref", "mapping", "origin", "part_of", "source_refs")
                if k in records[ref]
            }
            for ref in self.refs
        ]
        if question == "reported_delta":
            need(
                a["statistic"] != "individuals",
                "summary_not_reported",
                "statistic",
                MISSING,
            )
            self.limits.extend(["reported_values_only", "not_population_change"])
            if membership != "same":
                self.limits.append(
                    "not_same_plant_growth"
                    if profile["entity"] == "plant"
                    else "not_matched_entities"
                )
            if method != "same":
                self.limits.append("method_" + method)
            elif not versioned(a["method"]):
                self.limits.append("method_version_missing")
            if (
                not set(profile["requires"]) <= set(a["scope"])
                or a["scope"] != b["scope"]
            ):
                self.limits.append("scope_not_matched")
            if not a.get("survey") or not b.get("survey"):
                self.limits.append("survey_unverified")
            elif a["survey"] == b["survey"]:
                self.limits.append("same_survey")
            if a["statistic"] == "mean":
                self.limits.append("weighting_not_verified")
            return self.answer(b["number"] - a["number"], unit, "reported_values_only")
        return self.compare(
            a, b, question, profile, method, membership, local_ids, additive, parts
        )

    def compare(
        self, a, b, question, profile, method, membership, local_ids, additive, parts
    ):
        roots = (a, b)
        issues = []

        def check(ok, code, key, status=MISSING, refs=()):
            if not ok:
                issues.append(Stop(status, code, key, refs))

        def missing(predicate):
            return [r["ref"] for r in roots if not predicate(r)]

        check(
            a["statistic"] in ("sum", "individuals") and a["over"] != "time",
            "individual_values_missing",
            "statistic",
        )
        for attr in sorted(
            set(profile["requires"]) | set(a["scope"]) | set(b["scope"])
        ):
            x, y = a["scope"].get(attr), b["scope"].get(attr)
            if not x or not y:
                check(
                    False,
                    "scope_missing",
                    "scope." + attr,
                    refs=missing(lambda r, key=attr: key in r["scope"]),
                )
            else:
                check(x == y, "scope_changed", "scope." + attr, REVIEW)
        if not a.get("survey") or not b.get("survey"):
            check(
                False,
                "survey_missing",
                "survey",
                refs=missing(lambda r: r.get("survey")),
            )
        else:
            check(a["survey"] != b["survey"], "same_survey", "survey", REVIEW)
        if method != "same":
            check(
                False,
                "method_" + method,
                "method",
                MISSING if method == "unknown" else REVIEW,
                refs=missing(lambda r: r.get("method")),
            )
        elif not versioned(a["method"]):
            check(False, "method_version_missing", "method")
        check(
            a["complete"] and b["complete"],
            "coverage_unverified",
            "sample.complete",
            refs=missing(lambda r: r["complete"]),
        )
        check(
            a["n"] and b["n"],
            "sample_size_missing",
            "sample.n",
            refs=missing(lambda r: r["n"]),
        )
        if issues:
            return self.hold(*issues)
        self.basis.update(
            scope=a["scope"], surveys=[a["survey"], b["survey"]], procedure=a["method"]
        )
        self.limits.append("not_population_change")
        if a["statistic"] == "sum":
            need(
                additive,
                "non_additive_metric",
                "metric",
                REVIEW,
            )
        if question == "sample_rate_delta":
            need(profile.get("period_total"), "period_total_required", "metric", REVIEW)
            need(a["statistic"] == "sum", "period_sum_required", "statistic", REVIEW)
            need("duration_days" in self.basis, "interval_required", "time", MISSING)
            rates = [
                rate(r["number"], r["n"], Fraction(days))
                for r, days in zip(roots, self.basis["duration_days"])
            ]
            self.basis.update(
                rates=list(map(str, rates)),
                weighting="per_entity_per_24h",
            )
            if membership != "same":
                self.limits.append("not_matched_entities")
            self.limits.append("assumes_full_period_coverage")
            return self.answer(
                rates[1] - rates[0],
                f"{profile['unit']}/{profile['entity']}/day",
                "sample_daily_rates",
            )
        if question in ("measurement_mean_delta", "sample_mean_delta"):
            return self.averages(roots, question, profile, membership)
        need(not local_ids, "identity_not_stable", "sample.identity", MISSING)
        return self.totals(roots, question, parts, additive)

    def averages(self, roots, question, profile, membership):
        a, b = roots
        unit = a["canonical"]
        repeated = any(len(seq) > 1 for r in roots for seq in r["values"].values())
        if question == "measurement_mean_delta":
            need(
                a["statistic"] == "individuals",
                "individual_values_missing",
                "sample.values",
                MISSING,
            )

            def average(r):
                return mean([v for seq in r["values"].values() for v in seq])

            self.basis["weighting"] = "per_measurement"
            if any(len(set(map(len, r["values"].values()))) > 1 for r in roots):
                self.limits.append("unequal_sampling_frequency")
        else:

            def average(r):
                if r["statistic"] == "sum":
                    return r["number"] / r["n"]
                return mean([mean(seq) for seq in r["values"].values()])

            self.basis["weighting"] = "equal_per_entity"
        before, after = average(a), average(b)
        self.basis.update(means=[str(before), str(after)])
        if membership != "same":
            self.limits.append(
                "not_same_plant_growth"
                if profile["entity"] == "plant"
                else "not_matched_entities"
            )
        if repeated:
            self.basis["readings"] = [
                sum(map(len, r["values"].values())) for r in (a, b)
            ]
        label = (
            unit + "/" + profile["entity"]
            if profile["kind"] in ("count", "amount")
            else unit
        )
        return self.answer(
            after - before,
            label,
            "sample_averages"
            if question == "sample_mean_delta"
            else "measurement_averages",
        )

    def totals(self, roots, question, parts, additive):
        a, b = roots
        unit = a["canonical"]
        members_a, members_b = a["members"], b["members"]
        repeated = any(len(seq) > 1 for r in roots for seq in r["values"].values())
        need(additive, "non_additive_metric", "metric", REVIEW)
        need(not repeated, "repeat_measurements", "sample.values", REVIEW)
        need(members_a and members_b, "membership_missing", "sample.members", MISSING)
        common = members_a & members_b
        self.basis.update(
            common_count=len(common),
            excluded=[sorted(members_a - common), sorted(members_b - common)],
        )
        if question in ("baseline_total_delta", "baseline_direction"):
            need(
                members_a <= members_b,
                "baseline_members_missing",
                "sample.members",
                REVIEW,
            )
        need(common, "no_common_members", "sample.members", REVIEW)
        if common != members_a or common != members_b:
            self.limits.append("selected_members_only")
        x, y = [bounds(r, common, parts[r["ref"]]) for r in roots]
        self.basis["subtotals"] = [str(lo) if lo == hi else None for lo, hi in (x, y)]
        # Keep both inputs to the subtraction so an explanation can be audited.
        self.basis["selected_ranges"] = [
            {
                "ref": r["ref"],
                "min": str(low),
                "max": str(high),
                "components": [p["ref"] for p in parts[r["ref"]]],
            }
            for r, (low, high) in zip(roots, (x, y))
        ]
        low, high = y[0] - x[1], y[1] - x[0]
        self.basis["possible_delta"] = {"min": str(low), "max": str(high), "unit": unit}
        if low != high:
            self.basis["assumptions"] = [
                "nonnegative_additive_quantity",
                "disjoint_components",
            ]
        if question == "baseline_direction":
            possible = []
            if low < 0:
                possible.append("decreased")
            if low <= 0 <= high:
                possible.append("unchanged")
            if high > 0:
                possible.append("increased")
            self.basis["possible_directions"] = possible
            need(len(possible) == 1, "direction_uncertain", "sample.values", MISSING)
            if low != high:
                self.limits.append("magnitude_unknown")
            self.out.update(
                status="answered",
                value=possible[0],
                unit=None,
                reason="direction_from_bounds"
                if low != high
                else "direction_from_exact_delta",
            )
            return self.out
        need(low == high, "component_missing", "sample.values", MISSING)
        return self.answer(low, unit, "matched_totals")

    def time_mean(self, roots, records, window):
        self.refs.extend(r["ref"] for r in roots)
        need(len(roots) == len(records), "interval_means_required", "time", MISSING)
        need(window is not None, "window_required", "window", SELECT)
        frame = period(window)
        need(frame and frame[0] == "interval", "invalid_window", "window")
        need(
            all(
                r["when"]
                and r["when"][0] == "interval"
                and r["over"] == "time"
                and r["statistic"] == "mean"
                for r in roots
            ),
            "interval_means_required",
            "time",
            MISSING,
        )
        need(
            all(r["number"] is not None for r in roots),
            "measurement_missing",
            "value",
            MISSING,
        )
        need(
            all(
                versioned(r.get("method"))
                and set(r["profile"]["requires"]) <= set(r["scope"])
                for r in roots
            ),
            "station_or_method_missing",
            "scope",
            MISSING,
        )
        for key in ("metric", "canonical", "method", "scope"):
            need(
                all(r[key] == roots[0][key] for r in roots),
                key + "_changed",
                key,
                REVIEW,
            )
        ordered = sorted(roots, key=lambda r: r["when"][1])
        self.refs[:] = [r["ref"] for r in ordered]
        self.basis.update(
            window=window,
            profile=ordered[0]["profile"],
            sources=[
                {k: r[k] for k in ("ref", "mapping", "origin", "source_refs") if k in r}
                for r in ordered
            ],
            weighting="duration",
            scope=ordered[0]["scope"],
            method=ordered[0]["method"],
            metric=ordered[0]["metric"],
            mapping=[r["mapping"] for r in ordered],
        )
        self.limits.extend(ordered[0]["profile"]["limits"])
        _, start, end = frame
        t = start
        total = Fraction()
        gaps = []
        for r in ordered:
            _, left, right = r["when"]
            need(
                left >= start and right <= end,
                "interval_outside_window",
                "time",
                SELECT,
            )
            need(t <= left, "interval_overlap", "time", REVIEW)
            if t != left:
                gaps.append({"start": t.isoformat(), "end": left.isoformat()})
            total += r["number"] * micros(right - left)
            t = right
        if t != end:
            gaps.append({"start": t.isoformat(), "end": end.isoformat()})
        if gaps:
            self.basis["missing_intervals"] = gaps
            raise Stop(MISSING, "coverage_gap", "time")
        return self.answer(
            total / micros(end - start), roots[0]["canonical"], "duration_weighted"
        )

# SPDX-License-Identifier: MIT
"""Human classification of source records, separate from blind outcome labels."""

import hashlib
import json
from collections import Counter, defaultdict

from ..primitives import Stop, instant, text
from .intake import _mass, positive
from .profiles import TableError, read_json
from .table import _blank

SCHEMA = "cetra.record-check/1"
SIGNATURE = {"kind", "reviewer", "reviewed_at", "reason"}


def work_candidate(row):
    return row["role"] == "work" or (
        row["role"] == "unreported"
        and not _blank(row.get("source_id"))
        and _blank(row["value"])
        and _blank(row["unit"])
    )


def _task(group, day, metric, rows, **fields):
    if any("revision" not in row for row in rows):
        raise TableError("Record checks require explicit revisions.")
    # Bind the entire candidate set, even if a source reuses an old revision.
    payload = json.dumps(rows, sort_keys=True, separators=(",", ":"), default=str)
    return dict(
        group=group,
        day=day,
        metric=metric,
        snapshot=hashlib.sha256(payload.encode()).hexdigest(),
        decision=None,
        **fields,
    )


def _harvest(group, day, rows):
    sources = defaultdict(list)
    for row in rows:
        if not _blank(row.get("source_id")):
            sources[row["scope"], row["source_id"]].append(row)
    for (_, source), block in sorted(sources.items()):
        work = [r["_ref"] for r in block if work_candidate(r)]
        weights = [r for r in block if r["role"] == "independent"]
        if not work or not weights or len(work) + len(weights) != len(block):
            continue
        # Never resolve a unit error, mixed stages or known crop conflict by dropping a row.
        if any(not _blank(r["stage"]) and not text(r["stage"]) for r in block):
            continue
        if (
            len({r["stage"] if not _blank(r["stage"]) else "unknown" for r in block})
            > 1
        ):
            continue
        if len({r["crop"] for r in block if text(r.get("crop"))}) > 1:
            continue
        try:
            for r in weights:
                _mass(r)
        except TableError:
            continue
        yield _task(
            group,
            day,
            "mass",
            block,
            source_id=source,
            work=work,
            weights=[r["_ref"] for r in weights],
        )


def _tasks(groups, mean, pooled):
    for (group, metric), days in sorted(groups.items()):
        for day, lines in sorted(days.items()):
            if not mean:
                yield from _harvest(group, day, lines)
            elif len(lines) > 1 or (
                pooled and positive(lines[0].get("sample_count")) is None
            ):
                yield _task(
                    group, day, metric, lines, surveys=[r["_ref"] for r in lines]
                )


def _signed(decision, fields):
    if set(decision) != SIGNATURE | fields or not all(
        text(decision[k]) for k in SIGNATURE
    ):
        raise TableError("Check decision fields, reviewer, reason and reviewed_at.")
    try:
        instant(decision["reviewed_at"])
    except Stop:
        raise TableError("Use a timestamp with a UTC offset for reviewed_at.") from None


def _coverage(task, decision):
    kind = decision["kind"]
    if kind in ("separate", "unknown"):
        _signed(decision, set())
        return set()
    if kind != "included":
        raise TableError("Choose included, separate or unknown for this source.")
    _signed(decision, {"covered_by"})
    coverage = decision["covered_by"]
    if not isinstance(coverage, dict) or set(coverage) != set(task["work"]):
        raise TableError("For each work ref, list the weights that include it.")
    for work, refs in coverage.items():
        if (
            not isinstance(refs, list)
            or not refs
            or not all(map(text, refs))
            or len(set(refs)) != len(refs)
            or not set(refs) <= set(task["weights"])
        ):
            raise TableError("Use only current weight refs of the same source and day.")
        coverage[work] = sorted(refs)
    return set(coverage)


def _survey(lines, decision, pooled):
    kind = decision["kind"]
    if kind == "unknown":
        _signed(decision, set())
        return set()
    if any(
        r["mode"] != "reported_mean"
        or any(
            r.get(k) != lines[0].get(k)
            for k in ("scope", "version", "unit", "position", "method", "crop")
        )
        for r in lines
    ):
        raise TableError("Cannot combine or replace incompatible survey definitions.")
    refs = {r["_ref"] for r in lines}
    dropped = set()
    if kind == "repeat" and len(lines) > 1:
        if any(r.get("disjoint") == "yes" for r in lines):
            raise TableError(
                "Correct disjoint sample membership before treating surveys as repeats."
            )
        _signed(decision, {"accepted"} | ({"sample_counts"} if pooled else set()))
        if not text(decision["accepted"]) or decision["accepted"] not in refs:
            raise TableError("Choose one current survey of this day.")
        dropped = refs - {decision["accepted"]}
    elif pooled and kind == ("single" if len(lines) == 1 else "disjoint"):
        _signed(decision, {"sample_counts"})
    else:
        raise TableError(
            "Use repeat for a recount or pooled_mean_direction for distinct samples."
        )
    if pooled:
        counts = decision["sample_counts"]
        if not isinstance(counts, dict) or set(counts) != refs - dropped:
            raise TableError("Specify the sample count for each retained survey.")
        for row in lines:
            if row["_ref"] in dropped:
                continue
            count = positive(counts[row["_ref"]])
            if count is None or (
                not _blank(row.get("sample_count"))
                and count != positive(row["sample_count"])
            ):
                raise TableError("A positive sample count must agree with the source.")
            row["sample_count"] = count
            if kind == "disjoint":
                if not _blank(row.get("disjoint")) and row["disjoint"] != "yes":
                    raise TableError(
                        "Correct contradictory sample membership at the source."
                    )
                row["disjoint"] = "yes"
    return dropped


def resolve(groups, question, sheet, excluded):
    """Apply explicit decisions only. A blank task is a no-op. Groups are local copies."""
    form = read_json(sheet)
    if (
        not isinstance(form, dict)
        or set(form) != {"schema", "question", "tasks"}
        or form["schema"] != SCHEMA
        or form["question"]
        != ("mass_delta" if question == "mass_direction" else question)
        or not isinstance(form["tasks"], list)
    ):
        raise TableError("Record checks do not match this question.")
    mean = question.endswith("mean_direction")
    current = {
        item["snapshot"]: item
        for item in _tasks(groups, mean, question == "pooled_mean_direction")
    }
    for item in form["tasks"]:
        if not isinstance(item, dict) or not text(item.get("snapshot")):
            raise TableError("Invalid record check.")
        task = current.pop(item["snapshot"], None)
        # Priority is display-only. Never use an impact estimate as evidence.
        context = {k: v for k, v in item.items() if k != "impact"}
        if task is None or context != dict(task, decision=item.get("decision")):
            raise TableError(
                "Duplicate or stale check. Recheck the current source records."
            )
        decision = item["decision"]
        if decision is None:
            continue
        if not isinstance(decision, dict) or not text(decision.get("kind")):
            raise TableError("A decision must include its kind.")
        days = groups[task["group"], task["metric"]]
        lines = days[task["day"]]
        if mean:
            dropped = _survey(lines, decision, question == "pooled_mean_direction")
            anchor = min(set(task["surveys"]) - dropped)
            category = "rejected"
        else:
            dropped = _coverage(task, decision)
            anchor = task["weights"][0]
            category = "included_work"
            if decision["kind"] == "separate":
                for row in lines:
                    if row["_ref"] in task["work"]:
                        row["_independent_missing"] = True
        if dropped:
            excluded[category] = excluded.get(category, 0) + len(dropped)
        days[task["day"]] = [r for r in lines if r["_ref"] not in dropped]
        kept = next(r for r in lines if r["_ref"] == anchor)
        kept["_resolution"] = dict(task, decision=decision)


def record_form(groups, question, results, pair, joint):
    """Score only real adjacent comparisons. No imputed amounts or guessed survey answers."""
    mean = question.endswith("mean_direction")
    tasks = list(_tasks(groups, mean, question == "pooled_mean_direction"))
    by_day = defaultdict(list)
    for task in tasks:
        by_day[task["group"], task["metric"], task["day"]].append(task)
        task["impact"] = {"held_pairs": 0}
        if not mean:
            task["impact"].update(alone=0, with_others=0, comparisons=[])
    potential = Counter()
    for result in results:
        if result["status"] == "answered":
            continue
        key = (result["group"], result["metric"])
        dates = (result["from"], result["to"])
        relevant = [t for day in dates for t in by_day[(*key, day)]]
        if not relevant:
            continue
        for task in relevant:
            task["impact"]["held_pairs"] += 1
        if mean:
            info = result["basis"].get("candidate_pairs")
            if info:
                for task in relevant:
                    k = (
                        "resolve_before_only"
                        if task["day"] == result["from"]
                        else "resolve_after_only"
                    )
                    if info[k] == "always":
                        task["impact"]["guaranteed_if_resolved"] = (
                            task["impact"].get("guaranteed_if_resolved", 0) + 1
                        )
            continue
        # Each remaining blank independently blocks an exact mass difference.
        # Only one counterfactual per pair is needed, even with many sources.
        skip = {ref for task in relevant for ref in task["work"]}
        trial = {d: [r for r in groups[key][d] if r["_ref"] not in skip] for d in dates}
        candidate = pair(question, *key, *dates, trial, joint, False, None)
        if candidate["status"] == "answered":
            potential[len(relevant)] += 1
            for task in relevant:
                task["impact"]["alone" if len(relevant) == 1 else "with_others"] += 1
                task["impact"]["comparisons"].append(
                    {
                        "from": dates[0],
                        "to": dates[1],
                        "also_requires": [
                            {"day": t["day"], "source_id": t["source_id"]}
                            for t in relevant
                            if t is not task
                        ],
                    }
                )
    tasks.sort(
        key=lambda t: (
            -t["impact"].get("alone", 0),
            -t["impact"].get("with_others", 0),
            -t["impact"]["held_pairs"],
        )
    )
    stats = {"tasks": len(tasks), "pairs": len(results)}
    if question == "mean_direction":
        options = Counter()
        for r in results:
            info = r["basis"].get("candidate_pairs")
            if info:
                paths = (info["resolve_before_only"], info["resolve_after_only"])
                options[
                    "always"
                    if "always" in paths
                    else "sometimes"
                    if "sometimes" in paths
                    else "never"
                ] += 1
        stats["one_day_if_recount"] = {
            k: options[k] for k in ("always", "sometimes", "never")
        }
    if not mean:
        rows = [r for days in groups.values() for lines in days.values() for r in lines]
        linked = sum(len(t["work"]) for t in tasks)
        stats.update(
            linked_work_rows=linked,
            unmatched_work_rows=sum(work_candidate(r) for r in rows) - linked,
            other_missing_rows=sum(
                _blank(r["value"]) and not work_candidate(r) for r in rows
            ),
            answers_now=sum(r["status"] == "answered" for r in results),
            additional_if_all_included=sum(potential.values()),
            additional_by_checks_needed=dict(sorted(potential.items())),
            tasks_by_solo_gain=dict(
                sorted(Counter(t["impact"]["alone"] for t in tasks).items())
            ),
        )
    return {"schema": SCHEMA, "question": question, "tasks": tasks}, stats

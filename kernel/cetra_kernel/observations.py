# SPDX-License-Identifier: MIT
"""Validate and normalize a single upstream snapshot, preserving source references."""

from .catalog import conversion, identifier
from .primitives import INVALID, MISSING, REVIEW, Stop, decimal, need, period, text

KEYS = {
    "ref",
    "source_refs",
    "mapping",
    "origin",
    "metric",
    "value",
    "unit",
    "statistic",
    "over",
    "time",
    "scope",
    "sample",
    "survey",
    "method",
    "part_of",
    "missing_reason",
}


def normalize(raw, profiles):
    need(isinstance(raw, dict) and not set(raw) - KEYS, "unsupported_field", "row")
    for k in ("ref", "mapping", "metric", "statistic", "over", "unit"):
        need(text(raw.get(k)), "field_required", k)
    for k in ("survey", "method", "part_of", "missing_reason"):
        need(k not in raw or text(raw[k]), "invalid_field", k)
    for k in ("scope", "origin"):
        meta = raw.get(k, {})
        need(
            isinstance(meta, dict)
            and all(text(a) and text(b) for a, b in meta.items()),
            "invalid_field",
            k,
        )
    r = dict(raw)
    if "source_refs" in raw:
        refs = raw["source_refs"]
        need(
            isinstance(refs, list)
            and refs
            and all(map(text, refs))
            and len(set(refs)) == len(refs),
            "invalid_lineage",
            "source_refs",
        )
        r["source_refs"] = sorted(refs)
    r["scope"] = raw.get("scope", {})
    need(
        all(map(identifier, r["scope"])),
        "unsupported_scope",
        "scope",
    )
    need("time" not in raw or raw["time"], "invalid_time", "time")
    r["when"] = period(raw.get("time", {}))
    s = raw.get("sample", {})
    need(
        isinstance(s, dict)
        and not set(s) - {"n", "members", "values", "complete", "design", "identity"},
        "invalid_sample",
        "sample",
    )
    need("design" not in s or text(s["design"]), "invalid_design", "sample.design")
    need(
        "complete" not in s or type(s["complete"]) is bool,
        "invalid_coverage",
        "sample.complete",
    )
    need(
        s.get("identity", "stable") in ("stable", "round_local"),
        "invalid_identity",
        "sample.identity",
    )
    n = s.get("n")
    need(
        "n" not in s or (type(n) is int and 0 < n < 10**24),
        "invalid_denominator",
        "sample.n",
    )
    ids = s.get("members")
    if "members" in s:
        need(
            isinstance(ids, list)
            and ids
            and all(map(text, ids))
            and len(ids) == len(set(ids))
            and (n is None or n == len(ids)),
            "invalid_members",
            "sample.members",
        )
    profile = profiles.get(r["metric"])
    need(profile is not None, "unknown_metric", "metric")
    need(r["over"] == profile["entity"], "metric_entity_conflict", "over")
    factor = conversion(profile, r["unit"])
    r.update(profile=profile, canonical=profile["unit"])
    kind = r["statistic"]
    need(
        kind in ("sum", "mean", "individuals", "reading"),
        "unsupported_statistic",
        "statistic",
    )

    def value(x):
        v = decimal(x) * factor
        if profile["kind"] == "count":
            need(
                v >= 0 and (kind == "mean" or v.denominator == 1),
                "invalid_count",
                "value",
            )
        if profile["nonnegative"]:
            need(v >= 0, "negative_value", "value")
        return v

    v = raw.get("value")
    if kind == "individuals":
        need(
            "values" in s and v is None and r["over"] != "time",
            "invalid_individuals",
            "sample.values",
        )
    else:
        need("value" in r, "field_required", "value")
        need(
            (v is None) == ("missing_reason" in raw),
            "invalid_missing_reason",
            "missing_reason",
        )
    r["number"] = None if v is None else value(v)
    values = {}
    if "values" in s:
        sv = s["values"]
        need(
            isinstance(sv, dict)
            and sv
            and all(map(text, sv))
            and kind in ("sum", "individuals")
            and r["over"] != "time"
            and "missing_reason" not in r,
            "invalid_components",
            "sample.values",
        )
        need(
            (n is None or n == len(sv)) and (ids is None or set(sv) == set(ids)),
            "invalid_members",
            "sample.values",
        )
        for name in sorted(sv):
            points = sv[name] if isinstance(sv[name], list) else [sv[name]]
            need(
                points and (kind == "individuals" or len(points) == 1),
                "invalid_components",
                "sample.values",
            )
            values[name] = tuple(value(p) for p in points)
        if kind == "sum":
            need(
                sum(seq[0] for seq in values.values()) == r["number"],
                "component_total_conflict",
                "sample.values",
                REVIEW,
            )
    if ids is not None:
        r["sample"] = dict(s, members=sorted(ids))
    r.update(
        values=values,
        members=set(ids or values),
        n=n or len(ids or values) or None,
        complete=s.get("complete") is True,
    )
    return r


def prepare(rows, profiles):
    need(isinstance(rows, list), "invalid_observations", "observations")
    need(rows, "no_observations", "observations", MISSING)
    records, issues = {}, []
    for raw in rows:
        try:
            row = normalize(raw, profiles)
            ref = row["ref"]
            if ref in records and row != records[ref]:
                issues.append(Stop(REVIEW, "reference_conflict", "ref", [ref]))
            else:
                records[ref] = row
        except Stop as exc:
            ref = raw.get("ref") if isinstance(raw, dict) else None
            issues.append(
                Stop(
                    exc.issue["status"],
                    exc.issue["reason"],
                    exc.issue["field"],
                    [ref] if text(ref) else [],
                )
            )
    if issues:
        raise min(
            issues,
            key=lambda e: (
                e.issue["status"] != INVALID,
                e.issue["reason"],
                e.issue["field"],
                e.issue["refs"],
            ),
        )
    used = set(records)
    for ref in sorted(records):
        for source in records[ref].get("source_refs", []):
            if source in used:
                raise Stop(
                    REVIEW, "source_reused", "source_refs", sorted({ref, source})
                )
            used.add(source)
        r = records[ref]
        if "part_of" in r:
            parent = records.get(r["part_of"])
            if not parent or "part_of" in parent:
                raise Stop(INVALID, "invalid_parent", "part_of", [ref])
    return records

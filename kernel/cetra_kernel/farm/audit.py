# SPDX-License-Identifier: MIT
"""Check coverage without exporting values, source identifiers or raw error strings."""

from .profiles import TRACK, TableError, configure, read_profile
from .table import _blank, _columns, _parse, _rows, compare, summarize


def audit(
    table,
    farm,
    metric=None,
    columns=None,
    *,
    profile=None,
    exposures=None,
    period_end=None,
    strict=False,
    midnight_is_exact=False,
):
    """Inspect field and comparison coverage. Never bridge a malformed data row."""
    profile = read_profile(profile) if profile is not None else None
    rule = configure(farm, metric, profile, columns, period_end, strict)
    rows = _rows(table)
    if not rows:
        raise TableError("The table has no rows.")
    required = ["group", *(["start", "end"] if rule.get("period") else ["at"]), "value"]
    if exposures is None:
        required.extend(d["column"] for d in rule["per"])
    required.extend(rule["same"])
    if rule.get("dry_basis"):
        required.append(rule["dry_basis"]["column"])
    if rule.get("survey"):
        required.append("survey")
    if "min_confidence" in rule:
        required.extend(TRACK)
    # Find columns individually so a single missing required header remains actionable.
    found = {}
    problems = {}
    for key in required:
        item_rule = {"names": {key: rule["names"][key]}}
        given = {key: rule["columns"][key]} if key in rule["columns"] else {}
        try:
            match = _columns(rows, item_rule, given, require_core=False)
        except TableError:
            problems[key] = "check_mapping"
            continue
        if key in match:
            found[key] = match[key]
        else:
            problems[key] = "missing_column"
    for key, col in found.items():
        if list(found.values()).count(col) > 1:
            problems[key] = "check_mapping"
    fields = {}
    invalid = set()
    for key in required:
        if key in problems:
            fields[key] = {
                "status": problems[key],
                "filled": 0,
                "missing": len(rows),
                "invalid": 0,
            }
            continue
        col = found[key]
        missing_rows, invalid_rows = [], []
        for i, row in enumerate(rows, 1):
            if _blank(row.get(col)):
                missing_rows.append(i)
            else:
                try:
                    _parse(row[col], key, rule, col, i)
                except TableError:
                    invalid_rows.append(i)
                    invalid.add(i)
        missing, bad = len(missing_rows), len(invalid_rows)
        fields[key] = {
            "missing_rows": missing_rows,
            "invalid_rows": invalid_rows,
            "status": "invalid" if bad else "incomplete" if missing else "complete",
            "filled": len(rows) - missing - bad,
            "missing": missing,
            "invalid": bad,
        }
    report = {
        "rows": len(rows),
        "fields": fields,
        "input_columns_complete": all(
            v["status"] == "complete" for v in fields.values()
        ),
        "invalid_rows": sorted(invalid),
        "comparisons": None,
        "ready": False,
    }
    if invalid or "check_mapping" in problems.values():
        report["error"] = "invalid_rows" if invalid else "check_mapping"
        return report
    try:
        results = compare(
            rows,
            farm,
            metric,
            columns,
            profile=profile,
            period_end=period_end,
            strict=strict,
            midnight_is_exact=midnight_is_exact,
            exposures=exposures,
        )
    except TableError:
        report["error"] = "missing_columns" if problems else "invalid_table"
        return report
    report["comparisons"] = summarize(results)
    total = len(results)
    report["percent"] = {
        key: round(n * 100 / total, 2)
        for key, n in report["comparisons"]["status"].items()
    }
    report["ready"] = all(r["status"] == "answered" for r in results)
    return report

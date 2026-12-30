"""Check migration readiness of a local observation CSV. Never infer missing IDs."""

# SPDX-License-Identifier: MIT
import argparse
import csv
import json
import sys
from collections import Counter, defaultdict

from check import OBS, OPTIONAL, InputError, parse
from decide import RULES, decide, sort_key, text


def columns(header, mappings):
    if not header or "" in header or len(header) != len(set(header)):
        raise InputError("invalid_header", line=1)
    aliases = {}
    for mapping in mappings:
        key, _, name = mapping.partition("=")
        if key not in OBS + OPTIONAL or key in aliases or not name:
            raise InputError("invalid_mapping")
        if name not in header:
            raise InputError("missing_or_reused_column", key, 1)
        aliases[key] = name
    indices = {}
    for field in OBS + OPTIONAL:
        name = aliases.get(field, field)
        if name in header:
            index = header.index(name)
            if index in indices.values():
                raise InputError("missing_or_reused_column", field, 1)
            indices[field] = index
    if "plot" not in indices:
        raise InputError("missing_or_reused_column", "plot", 1)
    return indices


def audit(stream, *, plot=None, plant_set=None, mappings=(), details=False):
    if plot is not None and not text(plot):
        raise InputError("invalid_plot", "plot")
    if plant_set is not None and not text(plant_set):
        raise InputError("invalid_series", "plant_set")
    reader = csv.reader(stream, strict=True)
    header = next(reader, [])
    indices = columns(header, mappings)
    missing = [field for field in OBS if field not in indices]
    absent = [k for k in ("survey_id", "members") if k not in indices]
    rows = defaultdict(list)
    errors = defaultdict(list)
    gaps, invalid = Counter(), Counter()
    count = 0
    for row in reader:
        if not row:
            continue
        line = reader.line_num
        # Unknown row boundaries or plot IDs could silently change any comparison.
        if len(row) != len(header):
            raise InputError("invalid_width", line=line)
        key = row[indices["plot"]]
        if not text(key):
            raise InputError("missing_value", "plot", line)
        if plot is not None and key != plot:
            continue
        count += 1
        gaps.update(missing + absent)
        record = {}
        for field, i in indices.items():
            if not row[i]:
                gaps[field] += 1
            try:
                record[field] = parse(field, row[i], line)
            except InputError as exc:
                invalid[field] += 1
                errors[key].append(exc.issue)
        rows[key].append(record)
    if not count:
        raise InputError("plot_not_found" if plot is not None else "no_observations")

    statuses, reasons, membership = Counter(), Counter(), Counter()
    plots = []
    for key in sorted(rows, key=sort_key):
        # Skipping a bad record could make two older surveys look comparable.
        item = {}
        if missing or errors[key]:
            status, reason = (
                "invalid_input",
                "missing_columns" if missing else "invalid_csv",
            )
            if details:
                item["errors"] = errors[key]
        else:
            request = {"plot": key, "observations": rows[key]}
            if plant_set is not None:
                request["series"] = {"plant_set": plant_set}
            result = decide(request)
            fruit = result["fruit"]
            status, reason = fruit["status"], fruit["reason"]
            if "basis" in fruit:
                membership[fruit["basis"]["membership"]] += 1
            if details:
                item["checks"] = [
                    c for c in result["checks"] if c != "request_harvest_report"
                ]
                for field in (
                    "basis",
                    "available_series",
                    "evidence",
                    "invalid_fields",
                ):
                    if field in fruit:
                        item[field] = fruit[field]
        statuses[status] += 1
        reasons[reason] += 1
        if details:
            plots.append({"plot": key, "status": status, "reason": reason, **item})

    return {
        "rules": RULES,
        "mode": "strict",
        "input_rows": count,
        "missing_columns": missing + absent,
        "rows_missing": gaps,
        "rows_invalid": invalid,
        "plots": len(rows),
        "answered": statuses["answered"],
        "held": len(rows) - statuses["answered"],
        "by_status": statuses,
        "by_reason": reasons,
        "answered_membership": membership,
        **({"details": plots} if details else {}),
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("observations", help="UTF-8 observation CSV")
    cli.add_argument("--plot", help="restrict the audit to an exact plot ID")
    cli.add_argument(
        "--plant-set", help="select one series after revisions within each plot"
    )
    cli.add_argument("--map", action="append", default=[], metavar="FIELD=HEADER")
    cli.add_argument(
        "--details",
        action="store_true",
        help="include local plot IDs, evidence and field errors",
    )
    args = cli.parse_args()
    try:
        with open(args.observations, encoding="utf-8-sig", newline="") as stream:
            report = audit(
                stream,
                plot=args.plot,
                plant_set=args.plant_set,
                mappings=args.map,
                details=args.details,
            )
        code = 2 if report["by_status"]["invalid_input"] else int(bool(report["held"]))
    except InputError as exc:
        report, code = {"error": exc.issue}, 2
    except (OSError, UnicodeError, csv.Error, RecursionError):
        report, code = {"error": {"code": "unreadable_csv"}}, 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())

"""Validate one plot's tomato observations on this computer (Python 3.9+)."""

import argparse
import csv
import json
import re
import sys
from decimal import Decimal

from decide import CONDITIONS, decide, instant, text, whole

OBS = [
    "plot",
    "crop",
    "cycle",
    "id",
    "revision",
    "at",
    "method",
    "method_version",
    "plant_set",
    "plants",
    "fruit_count",
]
OPTIONAL = ["survey_id", "survey_at", "members"]
HARVEST = ["plot", "id", "revision", "status", "kg"]


class InputError(Exception):
    def __init__(self, code, column=None, line=None):
        self.issue = {"code": code, "column": column, "line": line}


def parse(key, value, line):
    if value == "" and key == "fruit_count":
        return None
    if not text(value):
        raise InputError("missing_value", key, line)
    if key in ("plants", "revision", "fruit_count"):
        if not re.fullmatch(r"[0-9]{1,16}", value) or not whole(
            int(value), 0 if key == "fruit_count" else 1
        ):
            raise InputError("invalid_integer", key, line)
        return int(value)
    if key in ("at", "survey_at") and instant(value) is None:
        raise InputError("invalid_timestamp", key, line)
    if key == "members":
        try:
            ids = json.loads(value)
        except (ValueError, RecursionError):
            raise InputError("invalid_members", key, line) from None
        if (
            not isinstance(ids, list)
            or not all(map(text, ids))
            or len(set(ids)) != len(ids)
        ):
            raise InputError("invalid_members", key, line)
        return ids
    if key == "status" and value not in ("draft", "confirmed"):
        raise InputError("invalid_status", key, line)
    if key == "kg":
        if (
            not re.fullmatch(r"[0-9]{1,10}(\.[0-9]{1,3})?", value)
            or Decimal(value) > 10**9
        ):
            raise InputError("invalid_kg", key, line)
        return float(value)
    return value


def read_rows(path, fields, plot, aliases, mode="strict"):
    with open(path, encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader, [])
        if not header or len(set(header)) != len(header):
            raise InputError("invalid_header", line=1)
        indices = {}
        columns = fields + (OPTIONAL if fields is OBS else [])
        for field in columns:
            name = aliases.get(field, field)
            if (
                name not in header
                and field not in aliases
                and (field in OPTIONAL or (mode == "compat" and field in CONDITIONS))
            ):
                continue
            if name not in header or header.index(name) in indices.values():
                raise InputError("missing_or_reused_column", field, 1)
            indices[field] = header.index(name)
        for row in reader:
            if not row:
                continue
            if len(row) != len(header):
                raise InputError("invalid_width", line=reader.line_num)
            if not text(row[indices["plot"]]):
                raise InputError("missing_value", "plot", reader.line_num)
            if row[indices["plot"]] != plot:
                continue
            yield {
                key: parse(key, row[i], reader.line_num) for key, i in indices.items()
            }


def read_resolution(path):
    # Ambiguous JSON keys could silently change a human decision.
    def unique(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError("duplicate field")
        return fields

    try:
        with open(path, encoding="utf-8-sig") as stream:
            return json.load(stream, object_pairs_hook=unique)
    except (OSError, ValueError, RecursionError):
        raise InputError("unreadable_resolution") from None


def run(args):
    aliases = {}
    for mapping in args.map:
        key, _, name = mapping.partition("=")
        if key not in OBS + HARVEST + OPTIONAL or not name or key in aliases:
            raise InputError("invalid_mapping")
        aliases[key] = name
    if args.plant_set is not None and not text(args.plant_set):
        raise InputError("invalid_series", "plant_set")
    if not text(args.plot):
        raise InputError("invalid_plot")
    observations = list(
        read_rows(args.observations, OBS, args.plot, aliases, args.mode)
    )
    if not observations:
        raise InputError("plot_not_found", "plot")
    data = {"plot": args.plot, "observations": observations, "mode": args.mode}
    if args.resolution is not None:
        data["resolution"] = read_resolution(args.resolution)
    if args.plant_set is not None:
        data["series"] = {"plant_set": args.plant_set}
    if args.harvest is not None:
        data["harvest_reports"] = list(
            read_rows(args.harvest, HARVEST, args.plot, aliases)
        )
    result = decide(data)
    if args.harvest is None:
        del result["harvest"]
        result["checks"].remove("request_harvest_report")
    reasons = [result[key]["reason"] for key in ("fruit", "harvest") if key in result]
    if any(reason.startswith("invalid_") for reason in reasons):
        return result, 2
    held = result["fruit"]["change"] is None or (
        args.harvest is not None and result["harvest"]["confirmed_kg"] is None
    )
    return result, int(held)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        choices=["strict", "compat"],
        default="strict",
        help="strict requires survey_id. compat allows time-only comparison when all survey IDs are absent",
    )
    parser.add_argument(
        "--plant-set", help="select one exact plant_set after revision resolution"
    )
    parser.add_argument(
        "--resolution",
        help="JSON file containing one review or a review history (one per survey)",
    )
    parser.add_argument("observations", help="UTF-8 CSV of tomato counts")
    parser.add_argument("--plot", required=True, help="exact plot ID")
    parser.add_argument(
        "--harvest", help="optional harvest CSV for one crop, period and yield class"
    )
    parser.add_argument(
        "--map",
        action="append",
        default=[],
        metavar="FIELD=HEADER",
        help="map a field to a local column name (repeatable)",
    )
    try:
        result, status = run(parser.parse_args())
    except InputError as exc:
        result, status = {"error": exc.issue}, 2
    except (OSError, UnicodeError, csv.Error):
        result, status = {"error": {"code": "unreadable_csv"}}, 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return status


if __name__ == "__main__":
    sys.exit(main())

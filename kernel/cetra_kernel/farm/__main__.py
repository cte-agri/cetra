# SPDX-License-Identifier: MIT
"""Local farm comparisons, completeness checks and historical replay."""

import argparse
import csv
import json
import sys

from . import audit, compare, compare_history, explain, farms, summarize


def main():
    cli = argparse.ArgumentParser(prog="python3 -m cetra_kernel.farm")
    cli.add_argument("file")
    cli.add_argument("--farm", required=True, choices=farms())
    cli.add_argument("--metric")
    cli.add_argument(
        "--midnight-is-exact",
        action="store_true",
        help="Trust midnight clocks in survey rows. Use only when confirmed by the source.",
    )
    cli.add_argument(
        "--profile",
        help="greenhouse_camera@1, orchard_camera@1 or a local JSON file with additional farm constraints",
    )
    cli.add_argument("--column", action="append", default=[], metavar="ITEM=NAME")
    cli.add_argument("--lang", choices=["en", "ja"], default="en")
    cli.add_argument("--period-end", choices=["exclusive", "inclusive"])
    cli.add_argument(
        "--exposures",
        help="Half-open group schedule CSV, or revision JSON during replay",
    )
    cli.add_argument("--known-at", help="Read revision JSON as known at this instant")
    cli.add_argument(
        "--observed-until", help="Inclusive event time cutoff for revision JSON"
    )
    cli.add_argument(
        "--strict",
        action="store_true",
        help="Hold when a comparison condition is absent",
    )
    output = cli.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true")
    output.add_argument(
        "--audit", action="store_true", help="Local CSV completeness report"
    )
    output.add_argument(
        "--summary",
        action="store_true",
        help="Counts without record IDs or measurements",
    )
    args = cli.parse_args()
    if any("=" not in c for c in args.column):
        cli.error("Use --column ITEM=NAME.")
    if (args.known_at is None) != (args.observed_until is None):
        cli.error("Supply --known-at and --observed-until together.")
    history = args.known_at is not None
    if args.audit and history:
        cli.error("--audit accepts the current CSV only.")
    try:
        columns = dict(c.split("=", 1) for c in args.column)
        if len(columns) != len(args.column):
            cli.error("Pass each column mapping once.")
        options = dict(
            columns=columns,
            profile=args.profile,
            period_end=args.period_end,
            strict=args.strict,
            midnight_is_exact=args.midnight_is_exact,
        )
        if args.audit:
            report = audit(
                args.file, args.farm, args.metric, exposures=args.exposures, **options
            )
            print(json.dumps(report, indent=2))
            return 0 if report["ready"] else 2 if "error" in report else 1
        if history:
            report = compare_history(
                args.file,
                args.farm,
                args.metric,
                observed_until=args.observed_until,
                known_at=args.known_at,
                exposure_history=args.exposures,
                **options,
            )
            results = report["results"]
        else:
            results = compare(
                args.file, args.farm, args.metric, exposures=args.exposures, **options
            )
            report = results
    except (OSError, ValueError, csv.Error) as exc:
        print(
            "Input error. Check the file locally."
            if args.summary or args.audit
            else exc,
            file=sys.stderr,
        )
        return 2
    if args.summary:
        print(json.dumps(summarize(results), indent=2))
    elif args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            "\n".join(explain(r, args.lang) for r in results)
            or (
                "対象時点に記録がありません。"
                if args.lang == "ja"
                else "No records at these cutoffs."
            )
        )
    return 1 if not results or any(r["status"] == "hold" for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())

# SPDX-License-Identifier: MIT
"""Print decisions or local diagnostics. Default output excludes source references."""

import argparse
import json
import sys
from pathlib import Path

from . import QUESTIONS, RULES, InputError, evaluate, inspect, read
from .api import decide
from .readers import decode


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "run":
        return run_request()
    cli = argparse.ArgumentParser(prog="python3 -m cetra_kernel")
    cli.add_argument("command", choices=["inspect", "evaluate"])
    cli.add_argument("file")
    cli.add_argument("question", nargs="?", choices=QUESTIONS)
    cli.add_argument(
        "--profiles", metavar="FILE", help="Additional metric definitions (JSON array)"
    )
    cli.add_argument("--map", metavar="MAP")
    cli.add_argument("--pair", nargs=2, metavar=("REF1", "REF2"))
    cli.add_argument("--window", nargs=2, metavar=("START", "END"))
    cli.add_argument(
        "--details", action="store_true", help="Include local IDs and basis"
    )
    args = cli.parse_args()
    if (args.command == "evaluate") != bool(args.question):
        cli.error("Use inspect FILE or evaluate FILE QUESTION.")
    window = dict(zip(("start", "end"), args.window)) if args.window else None
    try:
        rows = read(args.file, args.map)
        profiles = None
        if args.profiles:
            profiles = decode(Path(args.profiles).read_text(encoding="utf-8-sig"))
            if not isinstance(profiles, list):
                raise InputError("invalid_profiles")
        if args.command == "inspect":
            results = inspect(rows, profiles=profiles, pair=args.pair, window=window)
        else:
            results = [
                evaluate(
                    rows,
                    args.question,
                    profiles=profiles,
                    pair=args.pair,
                    window=window,
                )
            ]
    except (OSError, UnicodeError):
        print(json.dumps(InputError("unreadable_profiles").issue))
        return 2
    except InputError as exc:
        print(json.dumps(exc.issue, ensure_ascii=False, indent=2))
        return 2
    failed = any(r["status"] == "invalid_input" for r in results)
    if not args.details:
        results = [
            {k: v for k, v in r.items() if k not in ("evidence", "basis", "checks")}
            | {
                "schema": "cetra.kernel.summary/1",
                "required_fields": sorted({c["field"] for c in r["checks"]}),
            }
            | {
                "basis": {
                    k: v
                    for k, v in r["basis"].items()
                    if k
                    in (
                        "possible_delta",
                        "possible_directions",
                        "membership",
                        "method",
                        "common_count",
                        "weighting",
                        "duration_days",
                        "rates",
                        "assumptions",
                    )
                }
            }
            for r in results
        ]
    doc = (
        results[0]
        if args.command == "evaluate"
        else {"rules": RULES, "input_rows": len(rows), "answers": results}
    )
    print(json.dumps(doc, ensure_ascii=False, indent=2))
    return 2 if failed else 0


def run_request():
    """Full protocol response, including evidence. Accept a local file or stdin."""
    parser = argparse.ArgumentParser(prog="python3 -m cetra_kernel run")
    parser.add_argument(
        "request", help="Request JSON or - for stdin. Includes evidence in response."
    )
    args = parser.parse_args(sys.argv[2:])
    try:
        content = (
            sys.stdin.read()
            if args.request == "-"
            else Path(args.request).read_text(encoding="utf-8-sig")
        )
        result = decide(decode(content))
    except (OSError, UnicodeError, InputError):
        result = decide(None)
        result["reason"] = result["checks"][0]["code"] = "invalid_document"
        result["checks"][0]["field"] = "request"
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 2 if result["status"] == "invalid_input" else 0


if __name__ == "__main__":
    raise SystemExit(main())

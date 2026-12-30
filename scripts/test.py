"""Exercise the same local contract in Python, TypeScript and JavaScript."""

# SPDX-License-Identifier: MIT
import csv
import json
import random
import subprocess
import sys
import tempfile
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable


def run(*args, data=None, status=0):
    result = subprocess.run(
        args,
        cwd=ROOT,
        input=data,
        encoding="utf-8",
        stdout=subprocess.PIPE,
        check=False,
    )
    if result.returncode != status:
        raise SystemExit(
            f"{args[0]} {args[1]} exited {result.returncode}, expected {status}"
            f"\n{result.stdout[:1000]}"
        )
    return result.stdout


def implementations(stem):
    func = "decide.aggregate(**x)" if stem else "decide.decide(x)"
    python = f"import json,sys,decide; print(json.dumps([{func} for x in json.load(sys.stdin)]))"
    runners = {"Python": [PYTHON, "-c", python]}
    apply = "x => aggregate(x.observations, x)" if stem else "decide"
    for ext in ("mts", "mjs"):
        node = f"""
          import {{ readFileSync }} from 'node:fs';
          import {{ decide, aggregate }} from './decide.{ext}';
          const inputs = JSON.parse(readFileSync(0, 'utf8'));
          console.log(JSON.stringify(inputs.map({apply})));
        """
        runners[ext] = ["node", "--input-type=module", "-e", node]
    return runners


def check_contract(stem):
    flags = ["--expanded"] + (["--stem"] if stem else [])
    inputs = run(PYTHON, "verify.py", *flags, "--emit-inputs")
    with tempfile.TemporaryDirectory() as tmp:
        answers = Path(tmp) / "answers.json"
        for language, args in implementations(stem).items():
            answers.write_text(run(*args, data=inputs), encoding="utf-8")
            print(language, run(PYTHON, "verify.py", *flags, str(answers)).strip())
        # A wrong answer in the replay must fail even when every original passed.
        wrong = json.loads(answers.read_text(encoding="utf-8"))
        wrong[1] = None
        answers.write_text(json.dumps(wrong), encoding="utf-8")
        run(PYTHON, "verify.py", *flags, str(answers), status=1)


def normalized(value):
    # JSON booleans and numbers are distinct even though True == 1 in Python.
    if isinstance(value, dict):
        return sorted((key, normalized(v)) for key, v in value.items())
    if isinstance(value, list):
        return tuple(map(normalized, value))
    if isinstance(value, bool):
        return ("boolean", value)
    return value


def check_mutations(stem):
    seed = 20261229
    rng = random.Random(seed)
    name = "stem-cases.json" if stem else "cases.json"
    cases = json.loads((ROOT / name).read_text(encoding="utf-8"))
    inputs = [
        case["input"]
        for case in cases
        if isinstance(case["input"], dict)
        and isinstance(case["input"].get("observations"), list)
        and case["input"]["observations"]
        and all(isinstance(r, dict) for r in case["input"]["observations"])
    ]
    fields = ["id", "method_version"]
    fields += (
        ["stem_diameter", "month", "unit", "plant_id"]
        if stem
        else [
            "revision",
            "fruit_count",
            "survey_at",
            "at",
            "survey_id",
            "plant_set",
            "members",
        ]
    )
    values = [
        None,
        True,
        -1,
        0,
        1,
        1.5,
        10**20,
        "",
        "a ",
        "🍅",
        "Ａ",
        {},
        [],
        ["P", "P"],
        ["Q", "P"],
        [None],
        "2026-13",
        "2026-02-29T01:00:00Z",
        "2026-12-14T00:00:00.000001Z",
    ]
    batch = []
    for _ in range(1024):
        data = json.loads(json.dumps(rng.choice(inputs)))
        row = rng.choice(data["observations"])
        row[rng.choice(fields)] = rng.choice(values)
        if not stem:
            data["harvest_reports"] = [
                {
                    "id": "H",
                    "revision": 1,
                    "status": "confirmed",
                    "kg": rng.choice(
                        [0.5005, 0.0005, 0.000499, 0, 1.0005, 10**9, rng.choice(values)]
                    ),
                }
            ]
        replay = json.loads(json.dumps(data))
        for field in ("observations", "harvest_reports"):
            rows = replay.get(field)
            if rows:
                rows.append(rng.choice(rows))
                rng.shuffle(rows)
        if isinstance(replay.get("resolution"), list):
            replay["resolution"].reverse()
        batch.extend([data, replay])
    encoded = json.dumps(batch)
    reference = None
    for lang, args in implementations(stem).items():
        results = json.loads(run(*args, data=encoded))
        if len(results) != len(batch):
            raise SystemExit(f"{lang} result count differs")
        for i, result in enumerate(results):
            expected = results[i - i % 2] if reference is None else reference[i]
            if normalized(result) != normalized(expected):
                raise SystemExit(
                    f"{lang} mismatch {name} seed={seed} index={i}: {batch[i]} {expected} {result}"
                )
        if reference is None:
            reference = results
    print(f"{name} seed={seed}, {len(batch)} inputs including replays agree")


def check_survey_order():
    """Compare one reviewed interval and up to four distinct point surveys.

    The oracle never orders by interval ends. A survey is provably latest
    only if it starts strictly after every other remaining survey ends.
    """
    base = json.loads((ROOT / "sample.json").read_text(encoding="utf-8"))
    inputs, expected = [], []
    instants = range(8)
    for count in range(1, 5):
        for start, end in combinations(instants, 2):
            for points in combinations(instants, count):
                spans = [(start, end)] + [(t, t) for t in points]
                remaining = set(range(len(spans)))
                pair = []
                for _ in range(2):
                    latest = [
                        i
                        for i in remaining
                        if all(spans[i][0] > spans[j][1] for j in remaining if j != i)
                    ]
                    if len(latest) != 1:
                        break
                    pair.append(latest[0])
                    remaining.remove(latest[0])

                rows = [
                    {
                        **base["observations"][0],
                        "id": f"{i}.{tick}",
                        "survey_id": str(i),
                        "fruit_count": 3 * i + 1,
                        "at": f"2026-12-14T09:00:00.{tick:06}Z",
                    }
                    for i, (lo, hi) in enumerate(spans)
                    for tick in sorted({lo, hi})
                ]
                data = {"plot": base["plot"], "observations": rows}
                if 0 in pair:
                    data["resolution"] = {
                        "survey_id": "0",
                        "accepted": f"0.{start}@1",
                        "rejected": [f"0.{end}@1"],
                        "reason": "duplicate_count",
                        "resolved_by": "reviewer",
                    }
                inputs.append(data)
                if len(pair) == 2:
                    evidence = [f"{i}.{spans[i][0]}@1" for i in reversed(pair)]
                    expected.append(("comparable", 3 * (pair[0] - pair[1]), evidence))
                else:
                    expected.append(("survey_order_uncertain", None, None))
    payload = json.dumps(inputs)
    for language, args in implementations(False).items():
        results = json.loads(run(*args, data=payload))
        if len(results) != len(expected):
            raise SystemExit(f"{language} missing survey comparisons")
        for i, (result, (reason, change, evidence)) in enumerate(
            zip(results, expected)
        ):
            fruit = result["fruit"]
            if (
                fruit["reason"] != reason
                or fruit["change"] != change
                or (evidence and fruit["evidence"] != evidence)
            ):
                raise SystemExit(
                    f"{language} wrong survey pair for {inputs[i]}: {fruit}"
                )
    print(f"{len(inputs)} survey interval checks passed in all implementations")


def check_review_csv():
    cases = json.loads((ROOT / "cases.json").read_text(encoding="utf-8"))

    def fixture(name):
        return next(c["input"] for c in cases if c["name"] == name)

    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "survey.csv"
        review = Path(temp) / "choices.json"

        def check(data, reason, status, raw=None):
            rows = [dict(row, plot=data["plot"]) for row in data["observations"]]
            with path.open("w", newline="", encoding="utf-8") as out:
                writer = csv.DictWriter(out, fieldnames=list(rows[0]))
                writer.writeheader()
                for row in rows:
                    writer.writerow(
                        {
                            k: json.dumps(v) if k == "members" else v
                            for k, v in row.items()
                        }
                    )
            args = [PYTHON, "check.py", path, "--plot", data["plot"]]
            if "mode" in data:
                args += ["--mode", data["mode"]]
            if "resolution" in data:
                review.write_text(
                    raw or json.dumps(data["resolution"]), encoding="utf-8"
                )
                args += ["--resolution", review]
            result = json.loads(run(*args, status=status))
            if (
                result.get("fruit", {}).get("reason") != reason
                and result.get("error", {}).get("code") != reason
            ):
                raise SystemExit(f"Unexpected CSV decision: {result}")
            return result.get("fruit", {})

        check(
            fixture("strict will not count a recount as a new survey"),
            "survey_missing",
            1,
        )
        legacy = check(
            fixture("compat allows time only with a visible caveat"), "comparable", 0
        )
        if legacy.get("notes") != ["time_only"] or legacy["change"] != 3:
            raise SystemExit(f"Missing CSV caveat: {legacy}")
        rolled = check(
            fixture("third survey retires the first review"), "comparable", 0
        )
        if (
            rolled.get("ignored_resolutions") != ["S1"]
            or "resolution" in rolled
            or rolled["change"] != 12
        ):
            raise SystemExit(f"Unexpected review history: {rolled}")
        check(
            fixture("full review history includes both current choices"),
            "comparable",
            0,
        )

        check(
            fixture("a rejected time cannot reverse the change"),
            "survey_order_uncertain",
            1,
        )
        check(fixture("agreed survey instants resolve the overlap"), "comparable", 0)
        check(fixture("reused set with one replacement"), "plants_changed", 1)
        check(fixture("reviews are returned in survey order"), "comparable", 0)
        check(
            fixture("stale second choice prevents partial application"),
            "invalid_resolution",
            2,
        )
        check(
            fixture("reviews are returned in survey order"),
            "unreadable_resolution",
            2,
            '{"accepted":"A@1","accepted":"B@1"}',
        )
    print("CSV reviews and membership passed")


def check_csv():
    for path, options, status, reason, value in [
        ("observations.csv", [], 0, "comparable", 16),
        ("series.csv", [], 1, "series_required", None),
        ("series.csv", ["--plant-set", "set-1"], 0, "comparable", 16),
        ("series.csv", ["--plant-set", "set-2"], 0, "comparable", -5),
        ("series.csv", ["--plant-set", "absent"], 1, "series_not_found", None),
    ]:
        output = run(
            PYTHON, "check.py", path, "--plot", "tomato-a", *options, status=status
        )
        fruit = json.loads(output)["fruit"]
        if (fruit["reason"], fruit["change"]) != (reason, value):
            raise SystemExit(f"Unexpected decision for {path} {options}")
    print("CSV examples passed")


if __name__ == "__main__":
    for runtime, example in [
        (PYTHON, "example.py"),
        ("node", "example.mjs"),
        ("node", "example.mts"),
    ]:
        print(example, run(runtime, example, "cases.json").strip())
    check_contract(stem=False)
    check_contract(stem=True)
    check_csv()
    check_review_csv()
    check_survey_order()
    check_mutations(False)
    check_mutations(True)
    run(PYTHON, "scripts/test_migration.py")
    print("Migration checks passed")
    print(run(PYTHON, "scripts/test_windows.py").strip())

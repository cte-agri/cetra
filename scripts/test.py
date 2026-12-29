"""Exercise the same local contract in Python, TypeScript and JavaScript."""

# SPDX-License-Identifier: MIT
import json
import subprocess
import sys
import tempfile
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


def check_contract(stem):
    flags = ["--expanded"] + (["--stem"] if stem else [])
    inputs = run(PYTHON, "verify.py", *flags, "--emit-inputs")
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
    with tempfile.TemporaryDirectory() as tmp:
        answers = Path(tmp) / "answers.json"
        for language, args in runners.items():
            answers.write_text(run(*args, data=inputs), encoding="utf-8")
            print(language, run(PYTHON, "verify.py", *flags, str(answers)).strip())
        # A wrong answer in the replay must fail even when every original passed.
        wrong = json.loads(answers.read_text(encoding="utf-8"))
        wrong[1] = None
        answers.write_text(json.dumps(wrong), encoding="utf-8")
        run(PYTHON, "verify.py", *flags, str(answers), status=1)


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

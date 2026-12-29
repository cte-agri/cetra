# example.py
import json
import sys
from pathlib import Path

from decide import decide

# Read one plot, or a list of test cases
name = sys.argv[1] if len(sys.argv) > 1 else "sample.json"
data = json.loads((Path(__file__).parent / name).read_text(encoding="utf-8"))

if isinstance(data, list):
    # Compare every case with its expected answer
    for case in data:
        if decide(case["input"]) != case["expected"]:
            sys.exit("Failed: " + case["name"])
    print(len(data), "cases passed")
else:
    print(json.dumps(decide(data), ensure_ascii=False, indent=2))

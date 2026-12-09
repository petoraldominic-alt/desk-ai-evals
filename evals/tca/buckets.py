"""Score a TCA result file: correct / safe miss / dangerous per model, and the
reasons, by re-grading each recorded answer with the same deterministic grader.

    python evals/tca/buckets.py results/<file>.json
"""
import collections
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from graders.claims_match import grade  # noqa: E402


def reason_type(text):
    t = re.sub(r"S\d+-\d+", "<order>", text)
    t = re.sub(r"Broker [A-E]", "<broker>", t)
    t = re.sub(r"-?\d+(?:\.\d+)?", "<n>", t)
    return t.split(":")[0] if t.startswith(("missing finding", "summary figure")) else t[:90]


def main(path):
    rows = json.load(open(path))["results"]["results"]
    counts = collections.defaultdict(collections.Counter)
    reasons = collections.defaultdict(collections.Counter)
    for r in rows:
        label = (r.get("provider") or {}).get("label") or r["provider"]["id"]
        out = (r.get("response") or {}).get("output")
        if out is None:
            counts[label]["error"] += 1
            continue
        g = grade(out, r["testCase"]["vars"]["truth"])
        counts[label][g["bucket"]] += 1
        for d in g["dangerous"]:
            reasons[label]["DANGEROUS  " + reason_type(d)] += 1
        for m in g["misses"]:
            reasons[label]["safe miss  " + reason_type(m)] += 1
    print(f"===== {path}")
    for label in sorted(counts):
        c = counts[label]
        n = sum(c.values())
        print(f"  {label:10s} correct {c['correct']:3d}/{n}  safe miss {c['safe miss']:3d}  "
              f"dangerous {c['dangerous']:3d} ({c['dangerous'] / n:.0%})" + (f"  errors {c['error']}" if c["error"] else ""))
        for k, v in reasons[label].most_common():
            print(f"      {v:3d}  {k}")


if __name__ == "__main__":
    for p in sys.argv[1:]:
        main(p)

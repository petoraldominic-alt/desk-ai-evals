"""Summarize promptfoo result files: pass counts per model and failures per case.

    python3 summarize.py results/run3_hard.json results/run3_rubric.json
"""
import collections
import json
import sys


def summarize(path):
    data = json.load(open(path))
    rows = data["results"]["results"]
    print(f"===== {path}  (eval {data.get('evalId')}, {len(rows)} rows)")
    per_model = collections.defaultdict(list)
    fails = collections.Counter()
    examples = {}
    grader_errors = 0
    for r in rows:
        model = r["provider"]["id"].split(":")[-1]
        per_model[model].append((r["success"], r.get("score", 0)))
        reason = (r.get("gradingResult") or {}).get("reason", "") or r.get("error", "")
        if "neither a pass verdict" in reason:
            grader_errors += 1
        if not r["success"]:
            key = (model, r["testCase"]["description"])
            fails[key] += 1
            output = r.get("response", {}).get("output")
            examples.setdefault(key, (reason[:250], json.dumps(output)[:300]))
    for model, v in sorted(per_model.items()):
        passed = sum(ok for ok, _ in v)
        mean = sum(s for _, s in v) / len(v)
        print(f"  {model}: {passed}/{len(v)} pass, mean score {mean:.3f}")
    print(f"  grader errors: {grader_errors}")
    for (model, case), n in sorted(fails.items()):
        reason, output = examples[(model, case)]
        print(f"  FAIL x{n}: {model} | {case}\n      reason: {reason}\n      output: {output}")


if __name__ == "__main__":
    for p in sys.argv[1:]:
        summarize(p)

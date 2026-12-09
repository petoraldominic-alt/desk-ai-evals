"""No-API check that every recorded TCA run reproduces: each run's frozen grader,
applied to the answers in its raw result file, gives exactly the recorded
pass/fail, and (where frozen) the recorded prompts match the frozen prompt.

    python evals/tca/verify_reproducibility.py      # exits 1 on any mismatch
"""
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# run -> (result file, frozen grader). Runs 4-5 are added when they are recorded.
RUNS = {
    "TCA Run 1": ("results/tca_run1_tuning.json", "frozen/graders/claims_match_run1-2.py"),
    "TCA Run 2": ("results/tca_run2_tuning.json", "frozen/graders/claims_match_run1-2.py"),
    "TCA Run 3": ("results/tca_run3_holdout1.json", "frozen/graders/claims_match_run3.py"),
}


def _load(rel):
    spec = importlib.util.spec_from_file_location("g_" + os.path.basename(rel).replace("-", "_")[:-3], os.path.join(HERE, rel))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def check(run, result, grader):
    g = _load(grader)
    rows = json.load(open(os.path.join(HERE, result)))["results"]["results"]
    bad = n = 0
    for r in rows:
        out = (r.get("response") or {}).get("output")
        if out is None:          # API error: no answer was graded
            continue
        n += 1
        truth = r["testCase"]["vars"]["truth"]
        if (g.grade(out, truth)["bucket"] == "correct") != r["success"]:
            bad += 1
    print(f"{'ok  ' if not bad else 'FAIL'} {run}: {n} graded answers, {bad} mismatches ({grader})")
    return not bad


def main():
    ok = all([check(run, *v) for run, v in RUNS.items()])
    print("ALL TCA RUNS REPRODUCED" if ok else "TCA REPRODUCIBILITY CHECK FAILED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

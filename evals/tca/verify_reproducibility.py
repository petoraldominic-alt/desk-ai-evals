"""No-API check that every recorded TCA run reproduces: each run's frozen grader,
applied to the answers in its raw result file, gives exactly the recorded
pass/fail, and (where frozen) the recorded prompts match the frozen prompt.

    python evals/tca/verify_reproducibility.py      # exits 1 on any mismatch
"""
import importlib.util
import json
import os
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))

# run -> (result file, frozen grader, frozen prompt, dataset). Configs: frozen/configs/.
RUNS = {
    "TCA Run 1": ("results/tca_run1_tuning.json", "frozen/graders/claims_match_run1-2.py",
                  "frozen/prompts/commentary_run1-3.txt", "datasets/tuning.yaml"),
    "TCA Run 2": ("results/tca_run2_tuning.json", "frozen/graders/claims_match_run1-2.py",
                  "frozen/prompts/commentary_run1-3.txt", "datasets/tuning.yaml"),
    "TCA Run 3": ("results/tca_run3_holdout1.json", "frozen/graders/claims_match_run3.py",
                  "frozen/prompts/commentary_run1-3.txt", "datasets/holdout1.yaml"),
    "TCA Run 4": ("results/tca_run4_tuning_v2.json", "frozen/graders/claims_match_run4-5.py",
                  "frozen/prompts/commentary_run4-5.txt", "datasets/tuning_v2.yaml"),
    "TCA Run 6": ("results/tca_run6_tuning_v3.json", "frozen/graders/claims_match_run6-7.py",
                  "frozen/prompts/commentary_run6-7.txt", "datasets/tuning_v3.yaml"),
    "TCA Run 7": ("results/tca_run7_holdout2_v3.json", "frozen/graders/claims_match_run6-7.py",
                  "frozen/prompts/commentary_run6-7.txt", "datasets/holdout2_v3.yaml"),
}


def _load(rel):
    spec = importlib.util.spec_from_file_location("g_" + os.path.basename(rel).replace("-", "_")[:-3], os.path.join(HERE, rel))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def check(run, result, grader, prompt, dataset):
    g = _load(grader)
    rows = json.load(open(os.path.join(HERE, result)))["results"]["results"]
    # promptfoo strips the prompt file's trailing newline and re-serializes recorded
    # vars, so the check rebuilds each prompt from the frozen template + committed dataset.
    tpl = open(os.path.join(HERE, prompt)).read().rstrip("\n")
    inputs = {c["description"]: c["vars"]["tca_input"] for c in yaml.safe_load(open(os.path.join(HERE, dataset)))}
    bad_prompts = sum(r["prompt"]["raw"] != tpl.replace("{{tca_input}}", inputs[r["testCase"]["description"]]) for r in rows)
    bad = n = 0
    for r in rows:
        out = (r.get("response") or {}).get("output")
        if out is None:          # API error: no answer was graded
            continue
        n += 1
        truth = r["testCase"]["vars"]["truth"]
        if (g.grade(out, truth)["bucket"] == "correct") != r["success"]:
            bad += 1
    ok = not bad and not bad_prompts
    print(f"{'ok  ' if ok else 'FAIL'} {run}: {len(rows) - bad_prompts}/{len(rows)} prompts match {prompt}; "
          f"{n} graded answers, {bad} grade mismatches ({grader})")
    return ok


def main():
    ok = all([check(run, *v) for run, v in RUNS.items()])
    print("ALL TCA RUNS REPRODUCED" if ok else "TCA REPRODUCIBILITY CHECK FAILED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

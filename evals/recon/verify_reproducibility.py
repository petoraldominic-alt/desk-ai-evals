"""No-API check that every recorded reconciliation run reproduces: each run's frozen grader,
applied to the answers in its raw result file, gives exactly the recorded
pass/fail, and (where frozen) the recorded prompts match the frozen prompt.

    python evals/recon/verify_reproducibility.py      # exits 1 on any mismatch
"""
import importlib.util
import json
import os
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))

# run -> (result file, frozen grader, frozen prompt, dataset). Configs: frozen/configs/.
RUNS = {
    "Recon Run 1": ("results/recon_run1_tuning.json", "frozen/graders/recon_match_run1.py",
                    "frozen/prompts/explain_run1.txt", "datasets/tuning.yaml", "recon_input"),
    "Recon Run 3": ("results/recon_run3_holdout1.json", "frozen/graders/recon_match_run1.py",
                    "frozen/prompts/explain_run1.txt", "datasets/holdout1.yaml", "recon_input"),
    "Recon Run 4b": ("results/recon_run4b_holdout1_ablation.json", "frozen/graders/recon_match_run1.py",
                     "frozen/prompts/model_only_run4.txt", "datasets/holdout1.yaml", "raw_input"),
}
# Run 4 (stopped, setup failure) is not a result: its 4 saved rows are kept in
# results/recon_run4_aborted_partial.json for the record, not checked here.


def _load(rel):
    spec = importlib.util.spec_from_file_location("g_" + os.path.basename(rel).replace("-", "_")[:-3], os.path.join(HERE, rel))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def check(run, result, grader, prompt, dataset, var):
    g = _load(grader)
    rows = json.load(open(os.path.join(HERE, result)))["results"]["results"]
    # promptfoo strips the prompt file's trailing newline and re-serializes recorded
    # vars, so the check rebuilds each prompt from the frozen template + committed dataset.
    tpl = open(os.path.join(HERE, prompt)).read().rstrip("\n")
    inputs = {c["description"]: c["vars"][var] for c in yaml.safe_load(open(os.path.join(HERE, dataset)))}
    bad_prompts = sum(r["prompt"]["raw"] != tpl.replace("{{" + var + "}}", inputs[r["testCase"]["description"]]) for r in rows)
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
    print("ALL RECON RUNS REPRODUCED" if ok else "RECON REPRODUCIBILITY CHECK FAILED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

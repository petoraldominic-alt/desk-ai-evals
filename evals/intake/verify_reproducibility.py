"""Check that every recorded run (Runs 1-7) is reproduced by the frozen files.

No API calls. For each run manifest in runs/ and each result file it lists:
  1. prompt:   every recorded prompt equals the frozen prompt filled in with the
               case's instruction (promptfoo drops the template's final newline)
  2. grading:  re-grading each row with the current grader gives the recorded
               pass/fail (hard-check files only; rubric files are model-graded)
  3. numbers:  pass counts, or correct / safe miss / dangerous, match the
               numbers copied from RESULTS.md into the manifest
  4. validator: replaying the run's frozen validator on each recorded raw
               ticket gives the recorded verdict and output, row for row
Run 6 also checks the post-hoc replay table (validator_run6.py).

    python3 verify_reproducibility.py          # exits 1 on any mismatch
"""
import collections
import importlib.util
import json
import os
import sys

import yaml

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(ROOT)), "src"))  # validator v2 imports deskai
from buckets import bucket, provider_label  # noqa: E402
from graders.order_match import grade  # noqa: E402

failures = []


def fail(msg):
    failures.append(msg)
    print("  FAIL", msg)


def load_validate(path):
    full = os.path.join(ROOT, path)
    spec = importlib.util.spec_from_file_location(f"v_{abs(hash(full))}", full)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.validate


def as_ticket(o):
    if isinstance(o, dict):
        return o
    try:
        return json.loads(o)
    except Exception:
        return None


def check_file(run, res):
    path = os.path.join(ROOT, res["file"])
    data = json.load(open(path))
    rows = data["results"]["results"]
    name = res["file"]
    if not res["eval_id"].startswith("(") and data.get("evalId") != res["eval_id"]:
        fail(f"{name}: eval id {data.get('evalId')} != {res['eval_id']}")

    # 1. prompt
    prompt_file = res.get("prompt", run.get("prompt"))
    if prompt_file and res.get("check_prompt", True):
        template = open(os.path.join(ROOT, prompt_file)).read()
        bad = sum(1 for r in rows
                  if r["prompt"]["raw"] != template.replace("{{instruction}}", r["testCase"]["vars"]["instruction"]).rstrip("\n"))
        if bad:
            fail(f"{name}: {bad}/{len(rows)} recorded prompts differ from {prompt_file}")

    is_rubric = "rubric" in name
    # 2. grading
    if not is_rubric:
        bad = 0
        for r in rows:
            out = (r.get("response") or {}).get("output")
            if out is None:
                continue
            if grade(out, r["testCase"]["vars"]["expected"])["pass"] != r["success"]:
                bad += 1
        if bad:
            fail(f"{name}: current grader disagrees with the recorded result on {bad} rows")

    # 3. numbers
    if "expect_pass" in res:
        got = collections.defaultdict(lambda: [0, 0])
        for r in rows:
            key = "oracle" if res.get("oracle") else provider_label(r)
            got[key][0] += r["success"]
            got[key][1] += 1
        for k, want in res["expect_pass"].items():
            if list(got.get(k, [0, 0])) != list(want):
                fail(f"{name}: {k} passed {got.get(k)} but RESULTS.md says {want}")
    if "expect_buckets" in res:
        got = collections.defaultdict(collections.Counter)
        for r in rows:
            got[provider_label(r)][bucket(r)] += 1
        for k, want in res["expect_buckets"].items():
            have = {b: got[k][b] for b in ("correct", "safe miss", "dangerous")}
            if have != want:
                fail(f"{name}: {k} buckets {have} but RESULTS.md says {want}")

    # 4. validator
    vpath = run.get("validator")
    if vpath:
        validate = load_validate(vpath)
        n = bad = 0
        for r in rows:
            meta = (r.get("response") or {}).get("metadata") or {}
            if meta.get("raw_ticket") is None:
                continue
            n += 1
            out, problems = validate(meta["raw_ticket"], r["testCase"]["vars"]["instruction"])
            if problems != meta["validator_problems"] or out != r["response"]["output"]:
                bad += 1
        if bad:
            fail(f"{name}: {vpath} reproduces {n - bad}/{n} recorded verdicts")
        elif n:
            print(f"  ok   {name}: {vpath.split('/')[-1]} reproduces all {n} recorded verdicts")
    print(f"  ok   {name}" if not any(name in f for f in failures) else f"  --   {name} has failures")


def check_posthoc(run):
    exp = run.get("expect_posthoc_replay")
    if not exp:
        return
    validate = load_validate(run["posthoc_validator"])
    got = collections.defaultdict(collections.Counter)
    for r in json.load(open(os.path.join(ROOT, exp["file"])))["results"]["results"]:
        meta = (r.get("response") or {}).get("metadata") or {}
        raw = as_ticket(meta["raw_ticket"]) if "raw_ticket" in meta else as_ticket(r["response"].get("output"))
        model = "claude-" + provider_label(r).split(",")[0].split(" +")[0] + "-5-5"
        expected, text = r["testCase"]["vars"]["expected"], r["testCase"]["vars"]["instruction"]
        for arm, ticket in (("model only", raw), ("+ validator", validate(raw, text)[0] if raw else None)):
            ok = ticket is not None and grade(ticket, expected)["pass"]
            got[f"{model}, {arm}"][bucket({"success": ok, "response": {"output": ticket or ""}})] += 1
    for k, want in exp.items():
        if k in ("file", "note"):
            continue
        have = {b: got[k][b] for b in ("correct", "safe miss", "dangerous")}
        if have != want:
            fail(f"run 6 post-hoc replay: {k} {have} but RESULTS.md says {want}")
    print("  ok   run 6 post-hoc replay table" if not any("post-hoc" in f for f in failures) else "  --   post-hoc replay has failures")


def check_refdata(run):
    """Validators from v2 on read the securities master: its CSVs must be the ones the run used."""
    import hashlib
    repo = os.path.dirname(os.path.dirname(ROOT))
    for path, want in (run.get("refdata_sha256") or {}).items():
        got = hashlib.sha256(open(os.path.join(repo, path), "rb").read()).hexdigest()
        if got != want:
            fail(f"run {run['run']}: {path} changed since the run (sha256 {got[:12]} != {want[:12]})")


def main():
    for fn in sorted(os.listdir(os.path.join(ROOT, "runs"))):
        run = yaml.safe_load(open(os.path.join(ROOT, "runs", fn)))
        print(f"Run {run['run']}: {run['summary']}")
        check_refdata(run)
        for res in run["results"]:
            check_file(run, res)
        check_posthoc(run)
    print("\nALL RUNS REPRODUCED" if not failures else f"\n{len(failures)} MISMATCHES")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()

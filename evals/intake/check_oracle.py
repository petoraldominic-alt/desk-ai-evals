"""Oracle self-check on every dataset of every suite (intake, tca, recon): each case
answered with its own expected answer must pass the grader. No API calls (the
oracle providers are local).

    python evals/intake/check_oracle.py        # exits 1 unless every set is 100%
"""
import glob
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SUITES = [HERE, os.path.join(os.path.dirname(HERE), "tca"), os.path.join(os.path.dirname(HERE), "recon")]


def main():
    env = dict(os.environ)
    env.pop("ANTHROPIC_API_KEY", None)                 # prove no API key is needed
    env.setdefault("PROMPTFOO_PYTHON", sys.executable)
    env.setdefault("PROMPTFOO_DISABLE_TELEMETRY", "1")
    env.setdefault("PROMPTFOO_DISABLE_UPDATE", "1")
    failed = False
    for suite in SUITES:
        for path in sorted(glob.glob(os.path.join(suite, "datasets", "*.yaml"))):
            rel = os.path.relpath(path, suite)
            name = os.path.basename(suite) + "/" + rel
            with tempfile.TemporaryDirectory() as tmp:
                out = os.path.join(tmp, "oracle.json")
                proc = subprocess.run(["promptfoo", "eval", "-r", "file://providers/oracle.py", "-t", rel,
                                       "--no-cache", "--no-table", "--no-progress-bar", "-o", out],
                                      cwd=suite, env=env, capture_output=True, text=True)
                if not os.path.exists(out):
                    print(f"FAIL {name}: promptfoo wrote no results\n{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}")
                    failed = True
                    continue
                rows = json.load(open(out))["results"]["results"]
            passed = sum(r["success"] for r in rows)
            ok = passed == len(rows) and len(rows) > 0
            failed |= not ok
            print(f"{'ok  ' if ok else 'FAIL'} {name}: oracle {passed}/{len(rows)}")
    print("ORACLE 100% ON ALL SETS" if not failed else "ORACLE CHECK FAILED")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()

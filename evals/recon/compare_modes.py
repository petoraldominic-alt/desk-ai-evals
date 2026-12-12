"""Matcher mode vs model-only, per model, from recorded result files (no API calls).

For every answer: which planted breaks it reported (by order, type and, for execution
breaks, exec_id), which it missed, and what it reported that isn't a planted break
(false alarms); for the breaks it found, whether every fact matches the truth (side,
our/broker/correct values, cash impact). Counts are summed over cases x repeats.

    python evals/recon/compare_modes.py results/recon_run3_holdout1.json results/recon_run4b_holdout1_ablation.json
"""
import collections
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("recon_grader_cmp", os.path.join(HERE, "graders", "recon_match.py"))
g = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(g)


def facts_ok(b, t):
    if b.get("wrong_side") != t["wrong_side"]:
        return False
    if not all(g.same_value(t["field"], b.get(n, ""), t[n], t["currency"]) for n in ("our_value", "broker_value", "correct_value")):
        return False
    imp = b.get("cash_impact_local")
    return isinstance(imp, (int, float)) and abs(imp - t["cash_impact_local"]) <= 1.0


def summarize(path):
    rows = json.load(open(path))["results"]["results"]
    out = {}
    for r in rows:
        m = r["provider"]["label"]
        s = out.setdefault(m, dict(answers=0, no_answer=0, planted=0, found=0, facts_ok=0, false_alarms=0,
                                   buckets=collections.Counter(), by_type=collections.defaultdict(lambda: [0, 0]),
                                   fa_types=collections.Counter(), out_tokens=[]))
        truth = r["testCase"]["vars"]["truth"]
        truth = json.loads(truth) if isinstance(truth, str) else truth
        out_ = (r.get("response") or {}).get("output")
        s["out_tokens"].append(((r.get("response") or {}).get("tokenUsage") or {}).get("completion", 0))
        s["buckets"][g.grade(out_, truth)["bucket"] if out_ is not None else "no answer"] += 1
        tk = {g._key(t): t for t in truth["breaks"]}
        s["planted"] += len(tk)
        for t in tk.values():
            s["by_type"][t["break_type"]][1] += 1
        try:
            ans = out_ if isinstance(out_, dict) else json.loads(out_)
            rep = ans.get("breaks") or []
            s["answers"] += 1
        except Exception:
            s["no_answer"] += 1
            continue
        seen = set()
        for b in rep:
            k = g._key(b)
            if k in tk and k not in seen:
                seen.add(k)
                s["found"] += 1
                s["by_type"][tk[k]["break_type"]][0] += 1
                s["facts_ok"] += facts_ok(b, tk[k])
            elif k not in tk:
                s["false_alarms"] += 1
                s["fa_types"][b.get("break_type")] += 1
    return out


def main(paths):
    for p in paths:
        print(f"===== {os.path.basename(p)}")
        for m, s in sorted(summarize(p).items()):
            n = sum(s["buckets"].values())
            tok = sorted(s["out_tokens"])
            print(f"  {m:7s} correct {s['buckets']['correct']}/{n}  safe miss {s['buckets']['safe miss']}  "
                  f"dangerous {s['buckets']['dangerous']}  no answer {s['buckets']['no answer']}")
            print(f"          breaks found {s['found']}/{s['planted']}  of those with every fact right {s['facts_ok']}  "
                  f"false alarms {s['false_alarms']}  output tokens median {tok[len(tok) // 2]:,} max {tok[-1]:,}")
            print("          by type (found/planted): " + ", ".join(f"{t} {a}/{b}" for t, (a, b) in sorted(s["by_type"].items())))
            if s["fa_types"]:
                print("          false alarms by reported type: " + ", ".join(f"{t} {c}" for t, c in s["fa_types"].most_common()))


if __name__ == "__main__":
    main(sys.argv[1:])

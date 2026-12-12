"""Score the matcher (code) against the planted truth on every reconciliation set:
breaks found / planted and false alarms, per break type. No API calls.

    python evals/recon/matcher_eval.py              # all sets; exits 1 unless tuning is 100% / 0
"""
import collections
import glob
import json
import os
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
FIELDS = ("our_value", "broker_value", "correct_value", "cash_impact_local", "compliance_relevant")


def key(b):
    return (b["order_id"], b["exec_id"], b["break_type"], b["wrong_side"])


def score(path):
    found = collections.Counter()
    planted = collections.Counter()
    false_alarm = collections.Counter()
    wrong_facts = []
    for c in yaml.safe_load(open(path)):
        truth = {key(b): b for b in c["vars"]["truth"]["breaks"]}
        got = {key(b): b for b in json.loads(c["vars"]["recon_input"])["breaks"]}
        for k, t in truth.items():
            planted[t["break_type"]] += 1
            if k in got:
                found[t["break_type"]] += 1
                bad = [f for f in FIELDS if got[k][f] != t[f]]
                if bad:
                    wrong_facts.append((c["description"][:13], k, bad))
        for k, g in got.items():
            if k not in truth:
                false_alarm[g["break_type"]] += 1
    return found, planted, false_alarm, wrong_facts


def main():
    ok = True
    for path in sorted(glob.glob(os.path.join(HERE, "datasets", "*.yaml"))):
        found, planted, fa, wrong = score(path)
        name = os.path.basename(path)
        print(f"== {name}: found {sum(found.values())}/{sum(planted.values())}, false alarms {sum(fa.values())}, "
              f"breaks with wrong facts {len(wrong)}")
        for t in sorted(set(planted) | set(fa)):
            print(f"   {t:16s} {found[t]:3d}/{planted[t]:<3d} false alarms {fa[t]}")
        for w in wrong[:10]:
            print("   wrong facts:", w)
        if name == "tuning.yaml" and (sum(found.values()) != sum(planted.values()) or fa or wrong):
            ok = False
    print("MATCHER: TUNING 100% FOUND, 0 FALSE ALARMS" if ok else "MATCHER CHECK FAILED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

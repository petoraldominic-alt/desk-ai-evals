"""Build the reconciliation eval datasets from scenario seeds. SYNTHETIC data.

    python evals/recon/build_cases.py tuning holdout1     # writes only the named set(s)

Committed sets are never rebuilt by accident: name the set(s) to build. Each case
carries both inputs (recon_input for the matcher-mode prompt, raw_input for the
model-only ablation) and the planted truth.
"""
import json
import os
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from scenarios import build_scenario  # noqa: E402

SETS = {
    "tuning": range(400, 420),     # used to develop the prompts
    "holdout1": range(500, 520),   # never used for tuning; committed before any model run
}
HEADER = {
    "tuning": "Reconciliation, tuning set: 20 SYNTHETIC trading days (seeds 400-419), used to develop the prompts.",
    "holdout1": "Reconciliation, held-out set #1: 20 SYNTHETIC trading days (seeds 500-519). Never used for tuning;\n"
                "# committed before any model run on the reconciliation suite.",
}


def main(names):
    if not names:
        raise SystemExit(f"name the set(s) to build: {', '.join(SETS)}")
    for name in names:
        cases = []
        for seed in SETS[name]:
            s = build_scenario(seed)
            tr = s["truth"]
            types = sorted({b["break_type"] for b in tr["breaks"]})
            cases.append({
                "description": f"scenario {seed} | {s['trade_date']} | {len(tr['breaks'])} breaks | {', '.join(types)}",
                "metadata": {"seed": seed, "trade_date": s["trade_date"], "markets": s["markets"],
                             "matcher_found": len(s["matcher"])},
                "vars": {"recon_input": json.dumps(s["input"], separators=(",", ":")),
                         "raw_input": json.dumps(s["raw_input"], separators=(",", ":")),
                         "truth": tr},
            })
            print(name, cases[-1]["description"])
        with open(os.path.join(HERE, "datasets", f"{name}.yaml"), "w") as f:
            f.write(f"# {HEADER[name]}\n# Built by build_cases.py; FICTIONAL brokers; every trade is simulated.\n")
            yaml.safe_dump(cases, f, sort_keys=False, default_flow_style=None, width=1_000_000)


if __name__ == "__main__":
    main(sys.argv[1:])

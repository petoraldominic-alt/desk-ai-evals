"""Build the TCA eval datasets from scenario seeds. SYNTHETIC data.

    python evals/tca/build_cases.py holdout2     # writes only the named set(s)

Committed sets are never rebuilt by accident: name the set(s) to build.

The datasets are committed, so a later change to the simulator can't silently
change a recorded run's inputs.
"""
import json
import os
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from scenarios import build_scenario  # noqa: E402

SETS = {
    "tuning": range(100, 120),     # used to develop the prompt
    "holdout1": range(200, 220),   # never used for tuning; committed before any model run
    "holdout2": range(300, 320),   # built before the Route 2 engine change it measures
    # v2 tables (pairwise comparisons, list of brokers), same seeds: Runs 4-5
    "tuning_v2": range(100, 120),
    "holdout2_v2": range(300, 320),
    # v3: same tables as v2; expected answers under the post-Run 4 policy (best = best rankable broker)
    "tuning_v3": range(100, 120),
    "holdout2_v3": range(300, 320),
}

HEADER = {
    "tuning": "TCA commentary, tuning set: 20 SYNTHETIC scenarios (seeds 100-119), used to develop the prompt.",
    "holdout1": "TCA commentary, held-out set #1: 20 SYNTHETIC scenarios (seeds 200-219). Never used for tuning;\n"
                "# committed before any model run on the TCA suite.",
    "holdout2": "TCA commentary, held-out set #2: 20 SYNTHETIC scenarios (seeds 300-319). Never used for tuning;\n"
                "# committed before the engine change it measures (pairwise broker comparisons in the tables).",
    "tuning_v2": "TCA commentary, tuning set (seeds 100-119) with v2 tables: pairwise comparisons, list of brokers. SYNTHETIC.",
    "holdout2_v2": "TCA commentary, held-out set #2 (seeds 300-319) with v2 tables: pairwise comparisons, list of brokers.\n"
                   "# Same scenarios as holdout2.yaml (committed before the engine change; tests/test_tca_grader.py checks\n"
                   "# the orders, rankings and findings are identical). SYNTHETIC. Never used for tuning.",
    "tuning_v3": "TCA commentary, tuning set (seeds 100-119): v2 tables, expected answers under the post-Run 4 policy\n"
                 "# (the best broker = the lowest-cost broker with enough orders to rank). SYNTHETIC.",
    "holdout2_v3": "TCA commentary, held-out set #2 (seeds 300-319): v2 tables, expected answers under the post-Run 4 policy\n"
                   "# (the best broker = the lowest-cost broker with enough orders to rank). Same model input as holdout2_v2.yaml.\n"
                   "# SYNTHETIC. Never used for tuning; no model has seen it.",
}


def main(names):
    if not names:
        raise SystemExit(f"name the set(s) to build: {', '.join(SETS)}")
    for name in names:
        seeds = SETS[name]
        cases = []
        for seed in seeds:
            s = build_scenario(seed)
            tr = s["truth"]
            named = tr["recommendation"].get("brokers") or ([tr["recommendation"]["broker"]] if tr["recommendation"].get("broker") else [])
            cases.append({
                "description": f"scenario {seed} | {tr['recommendation']['action']}"
                               + (f" {', '.join(named)}" if named else "")
                               + f" | {len(tr['findings'])} findings",
                "metadata": {"seed": seed, "spec": s["spec"]},
                "vars": {"tca_input": json.dumps(s["input"], separators=(",", ":")), "truth": tr},
            })
            print(name, seed, cases[-1]["description"])
        path = os.path.join(HERE, "datasets", f"{name}.yaml")
        with open(path, "w") as f:
            f.write(f"# {HEADER[name]}\n# Built by build_cases.py; fictional brokers; every price and fill is simulated.\n")
            yaml.safe_dump(cases, f, sort_keys=False, default_flow_style=None, width=1_000_000)


if __name__ == "__main__":
    main(sys.argv[1:])

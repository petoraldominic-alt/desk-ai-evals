"""Build the TCA eval datasets from scenario seeds. SYNTHETIC data.

    python evals/tca/build_cases.py              # writes datasets/tuning.yaml and datasets/holdout1.yaml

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
}

HEADER = {
    "tuning": "TCA commentary, tuning set: 20 SYNTHETIC scenarios (seeds 100-119), used to develop the prompt.",
    "holdout1": "TCA commentary, held-out set #1: 20 SYNTHETIC scenarios (seeds 200-219). Never used for tuning;\n"
                "# committed before any model run on the TCA suite.",
}


def main():
    for name, seeds in SETS.items():
        cases = []
        for seed in seeds:
            s = build_scenario(seed)
            tr = s["truth"]
            cases.append({
                "description": f"scenario {seed} | {tr['recommendation']['action']}"
                               + (f" {tr['recommendation']['broker']}" if tr["recommendation"]["broker"] else "")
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
    main()

"""Replay the current validator on model tickets already recorded in a result file.

The validator is deterministic, so this needs no API calls. For each row it takes
the model's own ticket (the raw ticket for "+ validator" rows, the output for
model-only rows), applies validator.py as it is now, grades the result, and
buckets it (correct / safe miss / dangerous).

Use it to measure a validator change on recorded answers. Results on a set that
was seen before the change are post-hoc, not held-out evidence.

    python3 replay.py results/run6_holdout3.json
"""
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "src"))
from buckets import bucket  # noqa: E402
from graders.order_match import grade  # noqa: E402
from deskai.intake.validator import validate  # noqa: E402


def _ticket(o):
    if isinstance(o, dict):
        return o
    try:
        return json.loads(o)
    except Exception:
        return None


def replay(path):
    rows = json.load(open(path))["results"]["results"]
    out = collections.defaultdict(collections.Counter)
    for r in rows:
        meta = (r.get("response") or {}).get("metadata") or {}
        raw = _ticket(meta["raw_ticket"]) if "raw_ticket" in meta else _ticket(r["response"].get("output"))
        model = r["provider"].get("label", r["provider"]["id"]).split(",")[0].split(" +")[0]
        expected = r["testCase"]["vars"]["expected"]
        instruction = r["testCase"]["vars"]["instruction"]
        for arm, ticket in (("model only", raw),
                            ("+ validator (current)", validate(raw, instruction)[0] if raw else None)):
            ok = ticket is not None and grade(ticket, expected)["pass"]
            out[f"{model}, {arm}"][bucket({"success": ok, "response": {"output": ticket or ""}})] += 1
    print(f"===== replay on recorded tickets: {path}")
    for arm, c in sorted(out.items()):
        n = sum(c.values())
        print(f"  {arm:34s} correct {c['correct']:3d}/{n}   safe miss {c['safe miss']:3d}   dangerous {c['dangerous']:3d}")


if __name__ == "__main__":
    for p in sys.argv[1:]:
        replay(p)

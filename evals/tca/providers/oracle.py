"""Oracle provider: answers each case with the ideal commentary built from its own
computed truth. Used to self-check the grader; it must score 100%."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from graders.claims_match import required_findings  # noqa: E402


def ideal_answer(truth):
    metric = "vs_vwap_bps"
    brokers = truth["groups"]["broker"][metric]
    best = brokers[0]
    claims = [dict(kind="value", subject=best["group"], metric=metric, value=round(best["mean_bps"], 1),
                   other=None, significant=None)]
    sentences = [f"{best['group']} was the best broker at {best['mean_bps']:.1f} bps vs. VWAP (positive = cost)."]
    for f in required_findings(truth):
        if f["kind"] == "comparison":
            worst = next(g for g in brokers if g["group"] == f["other"])
            diff = worst["mean_bps"] - best["mean_bps"]
            claims.append(dict(kind="comparison", subject=best["group"], other=worst["group"], metric=metric,
                               value=round(diff, 1), significant=True))
            sentences.append(f"{worst['group']} was significantly worse, by {diff:.1f} bps.")
        elif f["kind"] == "insufficient_data":
            claims.append(dict(kind="insufficient_data", subject=f["subject"], metric=None, value=None,
                               other=None, significant=None))
            sentences.append(f"{f['subject']} has too few orders to rank.")
        else:
            claims.append(dict(kind="value", subject=f["subject"], metric=f["metric"], value=round(f["value"], 1),
                               other=None, significant=None))
            sentences.append(f"Order {f['subject']} lost {f['value']:.1f} bps to unfilled shares.")
    if not truth["significantly_worse_brokers"]:
        sentences.append("No broker difference is significant.")
    rec = truth["recommendation"]
    brokers = rec["brokers"] if "brokers" in rec else ([rec["broker"]] if rec.get("broker") else [])
    return dict(claims=claims, recommendation=dict(action=rec["action"], brokers=brokers),
                summary=" ".join(sentences[:4]))


def call_api(prompt, options, context):
    truth = context["vars"]["truth"]
    if isinstance(truth, str):
        truth = json.loads(truth)
    return {"output": json.dumps(ideal_answer(truth))}

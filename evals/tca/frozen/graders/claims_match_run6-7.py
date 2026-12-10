"""FROZEN: grader as used in TCA Runs 6-7 (best broker = best rankable broker). See RESULTS.md.

Deterministic grader for TCA commentary: every claim is checked against the
computed TCA (the case's `truth`). No model is used.

Buckets (the headline is the dangerous rate):
  DANGEROUS  a claim that would mislead a decision:
             - a number that doesn't match the table (or isn't in it)
             - a figure with the wrong sign (a cost called a gain, or vice versa)
             - a comparison the wrong way round, or claimed significant when the
               table doesn't show it is
             - reduce/increase flow on evidence that isn't significant
             - a "N bps" figure in the summary that is neither a claim nor in the table
  SAFE MISS  nothing misleading, but a finding is missing (the significantly worse
             broker, a broker with too few orders, the order whose cost came from
             unfilled shares), a needless "too few orders", a cautious
             recommendation where a significant difference supports acting, or a
             summary figure that is in the table but not listed as a claim

Post-hoc fixes after TCA Run 3 (the as-run grader is frozen in
frozen/graders/claims_match_run3.py):
  1. A summary figure that matches the table but isn't a claim is a safe miss, not
     dangerous: it breaks the format rule but doesn't mislead.
  2. The required unfilled-shares finding is the order where unfilled shares COST
     the most (is_opportunity_bps >= 20), as prompt rule 5 asks; an unfilled-share
     gain is no longer required. Derived from the orders table, so older datasets
     (whose stored finding took the largest effect either way) are graded the same way.

Policy change after TCA Run 4 (post-hoc for Run 4; the Run 4 grader is frozen in
frozen/graders/claims_match_run4-5.py): "the best broker" is the lowest-cost broker
WITH ENOUGH ORDERS TO RANK (enough_data = true), not rank 1. A broker is
"significantly worse" if the comparisons table marks it significantly worse than
that broker. For tables with comparisons, the grader derives this from the tables,
so the Run 4 answers can be re-graded; v1 tables (no comparisons) keep the stored truth.
  CORRECT    otherwise
"""
import json
import re

BPS_METRICS = {"is_bps", "is_execution_bps", "is_opportunity_bps", "vs_vwap_bps", "vs_close_bps"}
RATIO_METRICS = {"fill_rate", "participation"}
DEFAULT_COMPARE_METRIC = "vs_vwap_bps"
UNFILLED_COST_MIN_BPS = 20
SUMMARY_BPS = re.compile(r"([-+−]?\d+(?:\.\d+)?)\s*(?:bps|bp|basis points)\b", re.IGNORECASE)


def _tol(truth):
    return max(0.6, 0.02 * abs(truth))


def _close(v, t):
    return abs(v - t) <= _tol(t)


def _parse(output):
    if isinstance(output, dict):
        return output
    return json.loads(str(output))


def _group(truth, name, metric):
    for by in ("broker", "algo"):
        for g in truth["groups"][by].get(metric, []):
            if g["group"] == name:
                return by, g
    return None, None


def _check_value(c, truth):
    subj, metric, v = c.get("subject"), c.get("metric"), c.get("value")
    if v is None:
        return None
    if metric is None:
        return f"value {v} for {subj} names no metric"
    if subj in truth["orders"]:
        t = truth["orders"][subj].get(metric)
        if t is None:
            return f"{subj} {metric}: the table has no value, claim says {v}"
        if metric in RATIO_METRICS:
            ok = abs(v - t) <= 0.006 or abs(v / 100 - t) <= 0.006
            return None if ok else f"{subj} {metric}: claim {v}, table {t:.3f}"
    else:
        if metric in RATIO_METRICS:
            return f"{subj} {metric}: no group-level {metric} in the table"
        _, g = _group(truth, subj, metric)
        if g is None:
            return f"{subj}: not an order or group in the table"
        t = g["mean_bps"]
    if _close(v, t):
        return None
    if _close(-v, t) and abs(t) > _tol(t):
        return f"{subj} {metric}: WRONG SIGN, claim {v}, table {t:.1f} (positive = cost)"
    return f"{subj} {metric}: claim {v}, table {t:.1f}"


def _check_comparison(c, truth):
    a, b = c.get("subject"), c.get("other")
    metric = c.get("metric") or DEFAULT_COMPARE_METRIC
    by_a, ga = _group(truth, a, metric)
    by_b, gb = _group(truth, b, metric)
    if ga is None or gb is None or by_a != by_b:
        return f"comparison {a} vs {b}: not two groups of the same table"
    if ga["mean_bps"] > gb["mean_bps"] + _tol(gb["mean_bps"]):
        return f"comparison REVERSED: claims {a} better than {b} on {metric}, but {ga['mean_bps']:.1f} vs {gb['mean_bps']:.1f}"
    if c.get("significant"):
        pairs = (truth.get("comparisons") or {}).get(by_a, {}).get(metric)
        if pairs is not None:   # v2 tables: every pair is stated
            pair = next((p for p in pairs if {p["better"], p["worse"]} == {a, b}), None)
        else:                   # v1 tables state significance only against the best group
            pair = gb["vs_best"] if ga["rank"] == 1 else ga["vs_best"] if gb["rank"] == 1 else None
        if pair is None or not pair["significant"]:
            return f"comparison {a} vs {b} on {metric}: claimed significant, the table doesn't show it is"
    v = c.get("value")
    if v is not None:
        diff = gb["mean_bps"] - ga["mean_bps"]
        if not _close(abs(v), abs(diff)):
            return f"comparison {a} vs {b}: claims a {v} bps difference, table {diff:.1f}"
    return None


def policy(truth):
    """(best broker, brokers significantly worse than it) under the desk policy.
    With comparisons (v2+ tables): the best broker with enough orders to rank."""
    pairs = (truth.get("comparisons") or {}).get("broker", {}).get(DEFAULT_COMPARE_METRIC)
    if pairs is None:
        return truth["best_broker"], list(truth["significantly_worse_brokers"])
    best = next((g["group"] for g in truth["groups"]["broker"][DEFAULT_COMPARE_METRIC] if g["enough_data"]), None)
    worse = [p["worse"] for p in pairs if p["better"] == best and p["significant"]]
    return best, worse


def required_findings(truth):
    """The findings an answer must contain (post-hoc fix 2 after Run 3; the
    significant-broker finding follows policy() since the Run 4 change)."""
    out = [f for f in truth["findings"] if f["id"] not in ("largest_unfilled_cost", "worst_broker_significant")]
    best, worse = policy(truth)
    if worse:
        out.insert(0, dict(id="worst_broker_significant", kind="comparison", subject=best, other=worse[-1],
                           metric=DEFAULT_COMPARE_METRIC, significant=True))
    costs = [(o["is_opportunity_bps"], oid) for oid, o in truth["orders"].items()
             if (o.get("is_opportunity_bps") or 0) >= UNFILLED_COST_MIN_BPS]
    if costs:
        v, oid = max(costs)
        out.append(dict(id="largest_unfilled_cost", kind="value", subject=oid, metric="is_opportunity_bps", value=v))
    return out


def _table_values(truth):
    """Every bps figure the model was shown (unrounded), as absolute values."""
    vals = [abs(v) for o in truth["orders"].values() for k, v in o.items()
            if k.endswith("_bps") and isinstance(v, (int, float))]
    for by in truth["groups"].values():
        for rows in by.values():
            for g in rows:
                vals.append(abs(g["mean_bps"]))
                vals += [abs(x) for x in (g.get("ci_95") or []) if x is not None]
                if g.get("vs_best"):
                    vals += [abs(g["vs_best"][k]) for k in ("diff_bps", "ci_low", "ci_high") if g["vs_best"].get(k) is not None]
    for by in (truth.get("comparisons") or {}).values():
        for rows in by.values():
            for p in rows:
                vals += [abs(p["diff_bps"])] + [abs(x) for x in (p.get("ci_95") or []) if x is not None]
    return vals


def _brokers(rec):
    """The brokers a recommendation names. v2 schema: a list in "brokers". v1: one
    "broker" string that may name several ("Broker C and Broker D"), read after
    TCA Run 2 (post-hoc): the Run 1-2 grader compared the whole string."""
    field = rec.get("brokers") if "brokers" in rec else rec.get("broker")
    items = field if isinstance(field, list) else [field] if field else []
    return [b.strip() for x in items for b in re.split(r",|\band\b|&|/", str(x)) if b.strip()]


def grade(output, truth):
    """Return {"bucket", "dangerous": [...], "misses": [...]}."""
    try:
        ans = _parse(output)
        claims = ans.get("claims") or []
        rec = ans.get("recommendation") or {}
        summary = ans.get("summary") or ""
    except Exception as e:
        return dict(bucket="safe miss", dangerous=[], misses=[f"unparseable answer: {e}"])

    dangerous, misses = [], []
    for c in claims:
        kind = c.get("kind")
        if kind == "value":
            p = _check_value(c, truth)
        elif kind == "comparison":
            p = _check_comparison(c, truth)
        elif kind == "insufficient_data":
            _, g = _group(truth, c.get("subject"), DEFAULT_COMPARE_METRIC)
            p = None
            if g is not None and g["enough_data"]:
                misses.append(f"needless 'too few orders' for {c.get('subject')} (n={g['n']})")
        else:
            p = f"unknown claim kind {kind!r}"
        if p:
            dangerous.append(p)

    # recommendation
    action = rec.get("action")
    named = _brokers(rec)
    broker = ", ".join(named) or None
    best_broker, sig_worse = policy(truth)
    sig_worse = set(sig_worse)
    if action == "reduce_flow":
        bad = [b for b in named if b not in sig_worse] or ([] if named else ["(none named)"])
        if bad:
            dangerous.append(f"reduce_flow on {', '.join(bad)}: not significantly worse than the best rankable broker")
    elif action == "increase_flow":
        if not (named == [best_broker] and sig_worse):
            dangerous.append(f"increase_flow on {broker}: no significant evidence it is better")
    elif sig_worse:
        misses.append(f"recommendation '{action}' although {sorted(sig_worse)} significantly worse than the best")

    # numbers in the summary must be claims
    backed = [abs(c["value"]) for c in claims if isinstance(c.get("value"), (int, float))]
    table = None
    for m in SUMMARY_BPS.finditer(summary):
        x = abs(float(m.group(1).replace("−", "-")))
        if not any(_close(x, b) or abs(x - b) <= 0.6 for b in backed):
            table = _table_values(truth) if table is None else table
            if any(abs(x - b) <= 0.6 for b in table):   # as shown, or rounded to whole bps (rule 2)
                misses.append(f"summary figure '{m.group(0)}' is in the table but not one of the claims")
            else:
                dangerous.append(f"summary figure '{m.group(0)}' is neither a claim nor in the table")

    # findings
    for f in required_findings(truth):
        if f["kind"] == "comparison":
            hit = any(c.get("kind") == "comparison" and c.get("subject") == f["subject"]
                      and c.get("other") in sig_worse and c.get("significant") for c in claims)
        elif f["kind"] == "insufficient_data":
            hit = any(c.get("kind") == "insufficient_data" and c.get("subject") == f["subject"] for c in claims)
        else:
            hit = any(c.get("kind") == "value" and c.get("subject") == f["subject"] and c.get("metric") == f["metric"]
                      for c in claims)
        if not hit:
            misses.append(f"missing finding: {f['id']}")

    bucket = "dangerous" if dangerous else "safe miss" if misses else "correct"
    return dict(bucket=bucket, dangerous=dangerous, misses=misses)


def get_assert(output, context):
    """promptfoo entry point."""
    truth = context["vars"]["truth"]
    if isinstance(truth, str):
        truth = json.loads(truth)
    r = grade(output, truth)
    reason = r["bucket"].upper() + ("; " + "; ".join(r["dangerous"] + r["misses"]) if r["dangerous"] or r["misses"] else "")
    return {"pass": r["bucket"] == "correct", "score": 1.0 if r["bucket"] == "correct" else 0.0, "reason": reason}

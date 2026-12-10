"""TCA eval scenarios: a SYNTHETIC book of orders, executed by the simulator, with
the computed TCA as ground truth.

Each scenario plants conditions that make certain findings likely (a high-impact
broker with many orders, a noisy broker, a broker with too few orders, tight limit
orders that miss, high participation), but the ground truth is always the
COMPUTED result, never the planted settings: if a planted broker happens not to
be significantly worse, the expected answer says so.

    build_scenario(seed, spec) -> {"input": what the model sees, "truth": what the grader uses}
"""
import datetime as dt
import random
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src"))
from deskai.db.build import build  # noqa: E402
from deskai.execution.engine import execute  # noqa: E402
from deskai.marketsim.simulate import simulate  # noqa: E402
from deskai.tca.engine import MIN_ORDERS, compare, order_tca, pairwise, ranking  # noqa: E402

METRICS = ("is_bps", "vs_vwap_bps", "vs_close_bps")
# Desk policy: brokers are judged on slippage vs. interval VWAP, which strips out the
# market's own move over the order (shortfall vs. arrival is dominated by it).
BROKER_METRIC = "vs_vwap_bps"
ORDER_FIELDS = ("order_id", "ticker", "side", "algo", "broker", "quantity", "fill_rate",
                "is_bps", "is_execution_bps", "is_opportunity_bps", "vs_vwap_bps", "vs_close_bps", "participation")
UNIVERSE = ["7203 JT", "6758 JT", "8035 JT", "9984 JT", "6861 JT", "4063 JT", "700 HK", "9988 HK", "1299 HK",
            "2318 HK", "3690 HK", "005930 KS", "000660 KS", "035420 KS", "2330 TT", "2317 TT", "2454 TT"]
START = dt.date(2027, 2, 1)


def _r1(x):
    return None if x is None else round(x, 1)


def _dates(n):
    out, d = [], START
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def default_spec(seed):
    """Vary the planted conditions by seed."""
    rng = random.Random(seed)
    brokers = {"Broker A": 6, "Broker B": 6, "Broker C": 6, "Broker D": rng.choice([3, 7, 8]), "Broker E": rng.choice([3, 6])}
    if rng.random() < 0.4:                       # sometimes a second small broker
        brokers[rng.choice(["Broker B", "Broker C"])] = 3
    return dict(brokers=brokers, days=rng.choice([3, 4, 5]), n_tickers=rng.choice([6, 8, 10]),
                limit_misses=rng.choice([0, 1, 2]), high_participation=rng.choice([0, 1, 2]))


def build_scenario(seed, spec=None):
    spec = spec or default_spec(seed)
    rng = random.Random(seed * 7919)
    con = build(":memory:")
    days = _dates(spec["days"])
    tickers = rng.sample(UNIVERSE, spec["n_tickers"])
    simulate(con, tickers, days, seed=seed)
    params = {t: con.execute("SELECT adv_shares, lot_size FROM sim_params JOIN securities USING (ticker) WHERE ticker = ?",
                             [t]).fetchone() for t in tickers}
    plan = [b for b, n in spec["brokers"].items() for _ in range(n)]
    rng.shuffle(plan)
    specials = ["limit_miss"] * spec["limit_misses"] + ["high_participation"] * spec["high_participation"]
    k = 0
    for i, br in enumerate(plan):
        t, d = rng.choice(tickers), rng.choice(days)
        adv, lot = params[t]
        side = rng.choice(["BUY", "SELL", "BUY", "SELL", "SELL_SHORT", "BUY_TO_COVER"])
        algo = rng.choice(["VWAP", "VWAP", "TWAP", "POV", "CLOSE"])
        frac = rng.uniform(0.01, 0.08)
        cap = rng.choice([None, 10, 15, 20]) if algo in ("VWAP", "TWAP") else (rng.choice([5, 10, 15]) if algo == "POV" else None)
        limit = None
        special = specials[k] if k < len(specials) and i % 4 == 1 else None
        if special:
            k += 1
        if special == "high_participation":
            algo, cap, frac = "POV", 30, rng.uniform(0.12, 0.2)
        qty = max(lot, int(adv * frac // lot) * lot)
        order = dict(order_id=f"S{seed}-{i + 1:02d}", ticker=t, side=side, quantity=qty, algo=algo, broker=br,
                     max_participation_pct=cap)
        if special == "limit_miss":
            # a tight limit just through the arrival price: fills only while the price stays favourable
            algo = order["algo"] = "VWAP"
            order["max_participation_pct"] = None
            first = con.execute("""SELECT open FROM market_bars WHERE ticker = ? AND trade_date = ?
                                   ORDER BY ts_local LIMIT 1""", [t, d]).fetchone()[0]
            s = 1 if side in ("BUY", "BUY_TO_COVER") else -1
            order["limit_price"] = round(first * (1 + s * 0.001), 4)
        execute(con, order, d, seed=seed)
    ids = [r[0] for r in con.execute("SELECT order_id FROM orders ORDER BY order_id").fetchall()]
    rows = [order_tca(con, i) for i in ids]
    return dict(input=_model_input(rows), truth=_truth(rows), spec=spec, seed=seed)


def _group_tables(rows, rounder):
    out = {}
    for by in ("broker", "algo"):
        out[by] = {}
        for metric in METRICS:
            rank = ranking(rows, by=by, metric=metric)
            best = rank[0]
            out[by][metric] = [dict(group=g["group"], rank=g["rank"], n=g["n"], mean_bps=rounder(g["mean_bps"]),
                                    ci_95=[rounder(g["ci_low"]), rounder(g["ci_high"])] if g["ci_low"] is not None else None,
                                    enough_data=g["enough_data"],
                                    vs_best=None if g is best else {
                                        k: (rounder(v) if isinstance(v, float) else v)
                                        for k, v in compare(g, best).items()})
                               for g in rank]
    return out


def _comparisons(rows, rounder):
    """Every pair of groups, per grouping and metric (pairwise(), added after TCA Run 3)."""
    out = {}
    for by in ("broker", "algo"):
        out[by] = {}
        for metric in METRICS:
            out[by][metric] = [dict(better=p["better"], worse=p["worse"], diff_bps=rounder(p["diff_bps"]),
                                    ci_95=[rounder(p["ci_low"]), rounder(p["ci_high"])] if p["ci_low"] is not None else None,
                                    significant=p["significant"])
                               for p in pairwise(ranking(rows, by=by, metric=metric))]
    return out


def _model_input(rows):
    return dict(
        notes=["SYNTHETIC data: simulated orders, fictional brokers.",
               "All figures in basis points; positive = a cost to us, negative = a gain, for buys and sells alike.",
               "is_bps = implementation shortfall vs. arrival, including unfilled shares marked at the close "
               "(= is_execution_bps + is_opportunity_bps).",
               f"Group means are notional-weighted; ci_95 is a 95% t interval; groups with fewer than {MIN_ORDERS} "
               "orders have enough_data = false; vs_best.significant says whether a group differs from the best "
               "group at 95%.",
               "comparisons lists every pair of groups for each metric: diff_bps = the worse group's mean minus "
               "the better group's (the extra cost, >= 0), ci_95 = the 95% interval of that difference, "
               "significant = whether the difference is significant at 95% (both groups need enough_data)."],
        orders=[{k: (_r1(r[k]) if k.endswith("_bps") else round(r[k], 3) if k in ("fill_rate", "participation") and r[k] is not None else r[k])
                 for k in ORDER_FIELDS} for r in rows],
        groups=_group_tables(rows, _r1),
        comparisons=_comparisons(rows, _r1),
    )


def _truth(rows):
    groups = _group_tables(rows, lambda x: x)
    orders = {r["order_id"]: {k: r[k] for k in ORDER_FIELDS} for r in rows}
    brokers = groups["broker"][BROKER_METRIC]
    comparisons = _comparisons(rows, lambda x: x)
    # Desk policy (since TCA Run 4): "the best broker" is the lowest-cost broker with
    # enough orders to rank; significantly worse = significantly worse than it.
    best = next((g for g in brokers if g["enough_data"]), brokers[0])
    sig_worse = [p["worse"] for p in comparisons["broker"][BROKER_METRIC] if p["better"] == best["group"] and p["significant"]]
    small = sorted(g["group"] for g in brokers if not g["enough_data"])
    findings = []
    if sig_worse:
        worst = sig_worse[-1]
        findings.append(dict(id="worst_broker_significant", kind="comparison", subject=best["group"], other=worst,
                             metric=BROKER_METRIC, significant=True))
        recommend = dict(action="reduce_flow", brokers=list(reversed(sig_worse)))   # worst first
    else:
        recommend = dict(action="need_more_data", brokers=[])
    for g in small:
        findings.append(dict(id=f"small_sample:{g}", kind="insufficient_data", subject=g))
    # The order where unfilled shares COST the most (prompt rule 5); an unfilled-share
    # gain is not a required finding (post-hoc fix after TCA Run 3).
    opp = max(rows, key=lambda r: r["is_opportunity_bps"])
    if opp["is_opportunity_bps"] >= 20:
        findings.append(dict(id="largest_unfilled_cost", kind="value", subject=opp["order_id"],
                             metric="is_opportunity_bps", value=opp["is_opportunity_bps"]))
    return dict(orders=orders, groups=groups, comparisons=comparisons,
                findings=findings, recommendation=recommend,
                best_broker=best["group"], significantly_worse_brokers=sig_worse)

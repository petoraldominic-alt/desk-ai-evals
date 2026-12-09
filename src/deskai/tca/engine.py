"""Transaction cost analysis: the computed truth that the AI's commentary is graded against.

Sign convention: every slippage figure is in basis points and POSITIVE = A COST to
us, for buys and sells alike. s = +1 for BUY / BUY_TO_COVER, -1 for SELL / SELL_SHORT.

Per order (Q ordered, q filled, average fill price P, arrival price A, market
VWAP over the order's interval V, closing auction price C):
  implementation shortfall (vs. arrival, incl. unfilled shares):
      IS = [ sum_i s (p_i - A) q_i  +  s (C - A) (Q - q) ] / (A Q) x 1e4
         = execution cost            +  opportunity cost
      execution cost   = s (P - A) / A x 1e4 x q / Q
      opportunity cost = s (C - A) / A x 1e4 x (Q - q) / Q
      Convention: unfilled shares are marked at that day's closing auction price.
  slippage vs. interval VWAP = s (P - V) / V x 1e4   (filled shares only)
  slippage vs. close         = s (P - C) / C x 1e4   (filled shares only)
  The interval runs from the order's start to its last fill (or to the end of its
  window if it didn't complete), and includes the closing auction if it's inside.

Rankings: per group (broker, algo, ...), notional-weighted mean, its standard
error, and a 95% confidence interval (Student t). Two groups are "significantly
different" only if the 95% interval of their difference excludes zero. Groups with
fewer than MIN_ORDERS orders are flagged as too small to rank.

Pairwise comparisons (added after TCA Run 3): every pair of groups, so a reader
never has to compute a gap between two groups. For each pair, diff_bps = worse
minus better (>= 0, the extra cost of the worse group), with the 95% interval of
that difference and whether it is significant (both groups need MIN_ORDERS).
"""
import math

from deskai.execution.engine import side_sign

MIN_ORDERS = 5
# Two-sided 95% Student t quantiles, df 1..30; 1.96 beyond.
_T95 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145,
        2.131, 2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048,
        2.045, 2.042]


def t95(df):
    return _T95[df - 1] if 1 <= df <= 30 else 1.96


def order_tca(con, order_id):
    o = con.execute("SELECT * FROM orders WHERE order_id = ?", [order_id])
    cols = [d[0] for d in o.description]
    order = dict(zip(cols, o.fetchone()))
    fills = con.execute("SELECT ts_local, quantity, price FROM fills WHERE order_id = ? ORDER BY ts_local",
                        [order_id]).fetchall()
    s = side_sign(order["side"])
    Q, A = order["quantity"], order["arrival_price"]
    q = sum(f[1] for f in fills)
    P = sum(f[1] * f[2] for f in fills) / q if q else None
    C = con.execute("""SELECT close FROM market_bars WHERE ticker = ? AND trade_date = ? AND phase = 'CLOSE_AUCTION'""",
                    [order["ticker"], order["trade_date"]]).fetchone()[0]
    interval_end = fills[-1][0] if q == Q else order["end_local"]
    V, mkt_vol = con.execute("""SELECT sum(vwap * volume) / nullif(sum(volume), 0), sum(volume) FROM market_bars
                                WHERE ticker = ? AND ts_local BETWEEN ? AND ?""",
                             [order["ticker"], order["start_local"], interval_end]).fetchone()
    execution = s * (P - A) / A * 1e4 * q / Q if q else 0.0
    opportunity = s * (C - A) / A * 1e4 * (Q - q) / Q + 0.0   # + 0.0: no '-0.0' when fully filled
    return dict(
        order_id=order_id, ticker=order["ticker"], side=order["side"], algo=order["algo"], broker=order["broker"],
        trade_date=order["trade_date"], quantity=Q, filled_quantity=q, fill_rate=q / Q,
        arrival_price=A, avg_price=P, interval_vwap=V, close_price=C,
        notional=A * Q,
        is_bps=execution + opportunity, is_execution_bps=execution, is_opportunity_bps=opportunity,
        vs_vwap_bps=s * (P - V) / V * 1e4 if q else None,
        vs_close_bps=s * (P - C) / C * 1e4 if q else None,
        participation=q / mkt_vol if mkt_vol else None,
    )


def _wmean_se(xs, ws):
    W = sum(ws)
    m = sum(w * x for w, x in zip(ws, xs)) / W
    if len(xs) < 2:
        return m, None
    # standard error of a weighted mean (weights treated as fixed)
    se = math.sqrt(sum((w / W) ** 2 * (x - m) ** 2 for w, x in zip(ws, xs)) * len(xs) / (len(xs) - 1))
    return m, se


def ranking(rows, by="broker", metric="is_bps", min_orders=MIN_ORDERS):
    """Groups ranked best (lowest cost) first, with notional-weighted mean, SE and 95% CI."""
    groups = {}
    for r in rows:
        if r.get(metric) is None:
            continue
        groups.setdefault(r[by], []).append(r)
    out = []
    for g, rs in groups.items():
        m, se = _wmean_se([r[metric] for r in rs], [r["notional"] for r in rs])
        half = t95(len(rs) - 1) * se if se is not None else None
        out.append(dict(group=g, n=len(rs), mean_bps=m, se_bps=se,
                        ci_low=m - half if half is not None else None, ci_high=m + half if half is not None else None,
                        enough_data=len(rs) >= min_orders))
    out.sort(key=lambda d: d["mean_bps"])
    for i, d in enumerate(out, 1):
        d["rank"] = i
    return out


def pairwise(rank):
    """Every pair of groups from ranking(): better (lower cost) first."""
    out = []
    for i, better in enumerate(rank):
        for worse in rank[i + 1:]:
            c = compare(worse, better)
            out.append(dict(better=better["group"], worse=worse["group"], diff_bps=c["diff_bps"],
                            ci_low=c["ci_low"], ci_high=c["ci_high"], significant=c["significant"]))
    return out


def compare(a, b):
    """Is group a's mean cost different from group b's? (a, b: ranking() rows)"""
    diff = a["mean_bps"] - b["mean_bps"]
    if a["se_bps"] is None or b["se_bps"] is None:
        return dict(diff_bps=diff, ci_low=None, ci_high=None, significant=False)
    se = math.sqrt(a["se_bps"] ** 2 + b["se_bps"] ** 2)
    half = t95(min(a["n"], b["n"]) - 1) * se
    lo, hi = diff - half, diff + half
    return dict(diff_bps=diff, ci_low=lo, ci_high=hi,
                significant=bool(a["enough_data"] and b["enough_data"] and (lo > 0 or hi < 0)))

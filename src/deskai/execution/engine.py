"""Simulated execution: a parent order is sliced into child fills against
SYNTHETIC market bars, by algo, through a FICTIONAL broker.

Algos (window = start_time .. end_time, default the whole day):
  TWAP   equal slices over the window's continuous minutes; no auction.
  VWAP   slices follow the EXPECTED volume profile (never the realised one, so
         no look-ahead); if the window runs to the close, the closing auction
         gets its expected share of the day's volume.
  POV    each bar, take `rate` x that bar's volume (rate = the participation cap,
         default 10%), including the closing auction, until done.
  CLOSE  the whole order in the closing auction.

Every child is capped at max_participation_pct of the bar's volume, rounded
down to whole lots; shortfalls are carried into later bars (catch-up). With a
limit price, a child that would fill through the limit doesn't fill, and its
quantity is carried. Whatever is left at the end of the window is unfilled.

Fill price (ASSUMPTION, the square-root law of market impact; parameters are
synthetic, not calibrated):
    fill = bar_vwap x (1 + s x (impact + spread) + noise)
    s      = +1 for BUY / BUY_TO_COVER, -1 for SELL / SELL_SHORT
    impact = Y_broker x daily_vol x sqrt(shares executed so far, incl. this child / ADV)
    spread = spread_paid_broker x half the bid-ask spread (continuous trading only)
    noise  = N(0, noise_bps_broker), per child
Simplification: our fills don't move the simulated market, so the market's
VWAP and close are unaffected by our own trading.
"""
import datetime as dt
import hashlib
import math
import random

from deskai.marketsim.simulate import expected_profile, params

BUY_SIDES = {"BUY", "BUY_TO_COVER"}
SELL_SIDES = {"SELL", "SELL_SHORT"}
ALGOS = {"TWAP", "VWAP", "POV", "CLOSE"}
DEFAULT_POV_RATE = 10.0


def side_sign(side):
    s = str(side).upper()
    if s in BUY_SIDES:
        return 1
    if s in SELL_SIDES:
        return -1
    raise ValueError(f"unknown side {side!r}")


def broker(con, name):
    cur = con.execute("SELECT * FROM brokers WHERE broker = ?", [name])
    row = cur.fetchone()
    if row is None:
        raise ValueError(f"unknown broker {name!r}")
    return dict(zip([d[0] for d in cur.description], row))


def _hm(x):
    return x if isinstance(x, dt.time) else dt.datetime.strptime(str(x), "%H:%M").time()


def _bars(con, ticker, date, start, end):
    cur = con.execute("""SELECT ts_local, phase, open, vwap, volume FROM market_bars
                         WHERE ticker = ? AND trade_date = ? ORDER BY ts_local""", [ticker, date])
    rows = [dict(zip([d[0] for d in cur.description], r)) for r in cur.fetchall()]
    if not rows:
        raise ValueError(f"no market bars for {ticker} on {date}: run the simulator first")
    out = []
    for b in rows:
        t = b["ts_local"].time()
        if b["phase"] == "CONTINUOUS" and start <= t < end:
            out.append(b)
        elif b["phase"] == "CLOSE_AUCTION" and t <= end:
            out.append(b)
    return out


def _targets(con, algo, mic, bars, qty):
    """Cumulative target quantity after each bar (TWAP, VWAP); None for POV and CLOSE."""
    cont = [b for b in bars if b["phase"] == "CONTINUOUS"]
    if algo == "TWAP":
        weights = {b["ts_local"]: 1.0 for b in cont}
    elif algo == "VWAP":
        prof = dict(expected_profile(con, mic))
        auction_share = con.execute("SELECT close_auction_share FROM sim_assumptions WHERE exchange_mic = ?",
                                    [mic]).fetchone()[0]
        weights = {b["ts_local"]: prof[b["ts_local"].time()] * (1 - auction_share) for b in cont}
        for b in bars:
            if b["phase"] == "CLOSE_AUCTION":
                weights[b["ts_local"]] = auction_share
    else:
        return None
    total = sum(weights.values())
    cum, out = 0.0, {}
    for b in bars:
        cum += weights.get(b["ts_local"], 0.0)
        out[b["ts_local"]] = qty * cum / total
    return out


def execute(con, order, date, seed=7):
    """Simulate one parent order on one date. `order` keys: order_id, ticker, side,
    quantity (shares), algo, broker, and optional max_participation_pct, limit_price,
    start_time, end_time ("HH:MM", exchange local time). Stores the order and its
    fills; returns (order row, list of fills)."""
    p = params(con, order["ticker"])
    mic, lot, adv = p["exchange_mic"], p["lot_size"], p["adv_shares"]
    algo = str(order["algo"]).upper()
    if algo not in ALGOS:
        raise ValueError(f"algo must be one of {sorted(ALGOS)}, got {order['algo']!r}")
    qty = int(order["quantity"])
    if qty <= 0 or qty % lot:
        raise ValueError(f"quantity {qty} is not a positive whole number of {lot}-share lots")
    s = side_sign(order["side"])
    br = broker(con, order["broker"])
    cap = order.get("max_participation_pct")
    rate = (cap if cap is not None else DEFAULT_POV_RATE) / 100 if algo == "POV" else None
    limit = order.get("limit_price")
    start = _hm(order.get("start_time") or "00:00")
    end = _hm(order.get("end_time") or "23:59")
    bars = _bars(con, order["ticker"], date, start, end)
    if algo == "CLOSE":
        bars = [b for b in bars if b["phase"] == "CLOSE_AUCTION"]
    cont = [b for b in bars if b["phase"] == "CONTINUOUS"]
    if not bars:
        raise ValueError("the order's window contains no trading")
    # Arrival price: the first price at or after the order starts (first continuous
    # bar's open; for a CLOSE order placed before the close, the last continuous
    # price before the auction).
    if algo == "CLOSE":
        prior = con.execute("""SELECT close FROM market_bars WHERE ticker = ? AND trade_date = ?
                               AND phase = 'CONTINUOUS' ORDER BY ts_local DESC LIMIT 1""",
                            [order["ticker"], date]).fetchone()
        arrival = prior[0]
    else:
        arrival = cont[0]["open"] if cont else bars[0]["open"]
    targets = _targets(con, algo, mic, bars, qty)
    rng = random.Random(int(hashlib.sha256(f"{seed}|{order['order_id']}".encode()).hexdigest()[:16], 16))
    sigma = p["daily_vol_pct"] / 100
    half_spread = p["spread_bps"] / 2 / 1e4
    filled, fills = 0, []
    for b in bars:
        remaining = qty - filled
        if remaining <= 0:
            break
        if algo == "CLOSE":
            want = remaining
        elif algo == "POV":
            want = rate * b["volume"]
        else:
            want = targets[b["ts_local"]] - filled
        if cap is not None:
            want = min(want, cap / 100 * b["volume"])
        child = min(remaining, int((max(0.0, want) + 1e-6) // lot) * lot)   # tolerance: float targets like 299999.9999
        if child <= 0:
            continue
        impact = br["impact_y"] * sigma * math.sqrt((filled + child) / adv)
        spread = br["spread_paid"] * half_spread if b["phase"] == "CONTINUOUS" else 0.0
        noise = rng.gauss(0, br["noise_bps"] / 1e4)
        price = b["vwap"] * (1 + s * (impact + spread) + noise)
        if limit is not None and ((s > 0 and price > limit) or (s < 0 and price < limit)):
            continue
        filled += child
        fills.append(dict(order_id=order["order_id"], ts_local=b["ts_local"], phase=b["phase"], quantity=child,
                          price=price, bar_vwap=b["vwap"], impact_bps=impact * 1e4, spread_bps=spread * 1e4,
                          noise_bps=noise * 1e4))
    row = dict(order_id=order["order_id"], trade_date=date, ticker=order["ticker"], side=str(order["side"]).upper(),
               quantity=qty, algo=algo, broker=order["broker"], max_participation_pct=cap, limit_price=limit,
               start_local=dt.datetime.combine(date, bars[0]["ts_local"].time()),
               end_local=dt.datetime.combine(date, bars[-1]["ts_local"].time()),
               arrival_price=arrival, filled_quantity=filled, seed=seed)
    con.execute("DELETE FROM fills WHERE order_id = ?", [order["order_id"]])
    con.execute("DELETE FROM orders WHERE order_id = ?", [order["order_id"]])
    con.execute("INSERT INTO orders BY NAME SELECT * FROM (SELECT " +
                ", ".join(f"? AS {k}" for k in row) + ")", list(row.values()))
    if fills:
        con.executemany("INSERT INTO fills VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        [[f[k] for k in ("order_id", "ts_local", "phase", "quantity", "price", "bar_vwap",
                                         "impact_bps", "spread_bps", "noise_bps")] for f in fills])
    return row, fills

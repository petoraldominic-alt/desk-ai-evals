"""Synthetic one-minute bars for the four Phase 2 markets (TSE, HKEX, KRX, TWSE).

Everything produced here is SYNTHETIC: invented for testing execution and TCA.

Model (assumptions, documented, not calibrated):
  - Sessions come from the `sessions` table: one bar per minute of CONTINUOUS
    trading, no bars in a LUNCH break, and one CLOSE_AUCTION bar stamped at the
    auction's end time (the single uncross).
  - Expected volume: a U shape over the continuous minutes (heavy at the open and
    into the close; after a lunch break, a smaller bump at the reopen), scaled so
    that continuous volume = ADV x (1 - close_auction_share). The auction gets
    ADV x close_auction_share. Realised volume = expected x a day factor x
    per-minute noise (both lognormal, mean 1).
  - Price: a random walk in log price. Each minute's variance is the day's
    variance times that minute's share of the U shape (busy minutes move more).
    A lunch break adds a gap worth `lunch_gap_minutes` of variance. The auction
    adds a small extra move (5% of the daily volatility).
  - Each bar has 4 sub-steps; open/high/low/close come from them, and the bar's
    VWAP is their mean (equal volume per sub-step).
  - Seeded: the same seed, ticker and date always give the same bars.
  - Holidays are ignored: the caller chooses the trading dates.
"""
import datetime as dt
import hashlib
import math
import random

SUBSTEPS = 4
AUCTION_VOL_FRACTION = 0.05
DAY_FACTOR_SIGMA = 0.25
MINUTE_NOISE_SIGMA = 0.6


def _t(s):
    return dt.datetime.strptime(s, "%H:%M").time()


def session_phases(con, mic):
    rows = con.execute("SELECT phase, start_local, end_local FROM sessions WHERE exchange_mic = ? ORDER BY seq",
                       [mic]).fetchall()
    if not rows:
        raise ValueError(f"no trading sessions for {mic}: Phase 2 covers XTKS, XHKG, XKRX, XTAI")
    return [(p, _t(a), _t(b)) for p, a, b in rows]


def _minutes(start, end):
    out, t = [], dt.datetime.combine(dt.date(2000, 1, 1), start)
    stop = dt.datetime.combine(dt.date(2000, 1, 1), end)
    while t < stop:
        out.append(t.time())
        t += dt.timedelta(minutes=1)
    return out


def assumptions(con, mic):
    cur = con.execute("SELECT * FROM sim_assumptions WHERE exchange_mic = ?", [mic])
    return dict(zip([d[0] for d in cur.description], cur.fetchone()))


def expected_profile(con, mic):
    """[(minute start time, share of the day's continuous volume)], summing to 1.
    The schedule a VWAP algo follows: known in advance, unlike realised volume."""
    a = assumptions(con, mic)
    segments = [_minutes(s, e) for p, s, e in session_phases(con, mic) if p == "CONTINUOUS"]
    weights = []
    for k, mins in enumerate(segments):
        n = len(mins)
        open_w = a["profile_open_weight"] if k == 0 else 0.4 * a["profile_open_weight"]
        close_w = a["profile_close_weight"] if k == len(segments) - 1 else 0.3 * a["profile_close_weight"]
        for i, m in enumerate(mins):
            x = i / max(1, n - 1)
            weights.append((m, 1 + open_w * math.exp(-x / 0.08) + close_w * math.exp(-(1 - x) / 0.08)))
    total = sum(w for _, w in weights)
    return [(m, w / total) for m, w in weights]


def close_auction_time(con, mic):
    for p, _, e in session_phases(con, mic):
        if p == "CLOSE_AUCTION":
            return e
    raise ValueError(f"no closing auction for {mic}")


def _rng(seed, ticker, date):
    h = hashlib.sha256(f"{seed}|{ticker}|{date.isoformat()}".encode()).hexdigest()
    return random.Random(int(h[:16], 16))


def _lognormal_mean1(rng, sigma):
    return math.exp(rng.gauss(-sigma * sigma / 2, sigma))


def params(con, ticker):
    cur = con.execute("""SELECT s.ticker, s.exchange_mic, s.lot_size, p.adv_shares, p.daily_vol_pct, p.spread_bps
                         FROM securities s JOIN sim_params p USING (ticker) WHERE s.ticker = ?""", [ticker])
    row = cur.fetchone()
    if row is None:
        raise ValueError(f"{ticker}: no simulation parameters (Phase 2 covers TSE, HKEX, KRX, TWSE equities)")
    return dict(zip([d[0] for d in cur.description], row))


def simulate_day(con, ticker, date, start_price, seed=7):
    """Bars for one ticker and day, as dicts. Returns (bars, closing auction price)."""
    p = params(con, ticker)
    mic = p["exchange_mic"]
    a = assumptions(con, mic)
    rng = _rng(seed, ticker, date)
    sigma_day = p["daily_vol_pct"] / 100
    profile = expected_profile(con, mic)
    n_cont = len(profile)
    lunch_var = sigma_day ** 2 * a["lunch_gap_minutes"] / n_cont
    cont_var = sigma_day ** 2 - lunch_var
    lot = p["lot_size"]
    day_factor = _lognormal_mean1(rng, DAY_FACTOR_SIGMA)
    cont_volume = p["adv_shares"] * (1 - a["close_auction_share"]) * day_factor

    bars, logp = [], math.log(start_price)
    phases = session_phases(con, mic)
    shares = dict(profile)
    for phase, start, end in phases:
        if phase == "LUNCH":
            logp += rng.gauss(0, math.sqrt(lunch_var))
            continue
        if phase == "CLOSE_AUCTION":
            logp += rng.gauss(0, sigma_day * AUCTION_VOL_FRACTION)
            px = math.exp(logp)
            vol = p["adv_shares"] * a["close_auction_share"] * day_factor * _lognormal_mean1(rng, DAY_FACTOR_SIGMA)
            bars.append(dict(ticker=ticker, trade_date=date, ts_local=dt.datetime.combine(date, end), phase=phase,
                             open=px, high=px, low=px, close=px, vwap=px, volume=int(vol // lot * lot)))
            continue
        for m in _minutes(start, end):
            step_sd = math.sqrt(cont_var * shares[m] / SUBSTEPS)
            path = [math.exp(logp)]
            for _ in range(SUBSTEPS):
                logp += rng.gauss(0, step_sd)
                path.append(math.exp(logp))
            vol = cont_volume * shares[m] * _lognormal_mean1(rng, MINUTE_NOISE_SIGMA)
            bars.append(dict(ticker=ticker, trade_date=date, ts_local=dt.datetime.combine(date, m), phase=phase,
                             open=path[0], high=max(path), low=min(path), close=path[-1],
                             vwap=sum(path[1:]) / SUBSTEPS, volume=int(vol // lot * lot)))
    return bars, bars[-1]["close"]


def simulate(con, tickers, dates, seed=7):
    """Simulate and store bars for each ticker over consecutive trading dates.
    Day 1 starts at the (synthetic) reference price; each later day starts at the
    previous close. Replaces any bars already stored for those tickers and dates."""
    n = 0
    for ticker in tickers:
        price = con.execute("SELECT ref_price FROM ref_prices WHERE ticker = ? ORDER BY price_date DESC LIMIT 1",
                            [ticker]).fetchone()[0]
        for date in dates:
            bars, price = simulate_day(con, ticker, date, price, seed)
            con.execute("DELETE FROM market_bars WHERE ticker = ? AND trade_date = ?", [ticker, date])
            con.executemany("""INSERT INTO market_bars VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, true)""",
                            [[b["ticker"], b["trade_date"], b["ts_local"], b["phase"], b["open"], b["high"],
                              b["low"], b["close"], b["vwap"], b["volume"], seed] for b in bars])
            n += len(bars)
    return n

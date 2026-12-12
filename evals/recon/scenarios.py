"""Reconciliation eval scenarios: one SYNTHETIC trading day per seed, executed by the
simulator through FICTIONAL brokers, with planted breaks and traps
(evals/recon/DEFINITIONS.md).

    build_scenario(seed) -> {"input": matcher's breaks (recon prompt),
                             "raw_input": the raw files (model-only ablation),
                             "truth": planted breaks, traps, and each order's facts,
                             "matcher": what the matcher found}

The truth is what was PLANTED, computed by plant.py from the definitions, never the
matcher's output: the matcher is measured against it.
"""
import datetime as dt
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src"))
from deskai.db.build import build  # noqa: E402
from deskai.execution.engine import execute  # noqa: E402
from deskai.marketsim.simulate import simulate  # noqa: E402
from deskai.recon import plant  # noqa: E402
from deskai.recon.books import build_books  # noqa: E402
from deskai.recon.matcher import find_breaks  # noqa: E402
from deskai.recon.refdata import is_trading_day, settlement_date  # noqa: E402

TYPES = ["quantity", "price", "missing_fill", "duplicate_fill", "side", "short_marking",
         "settlement_date", "commission", "wrong_broker"]
# Trade dates around Lunar New Year and Japanese holidays, inside every calendar's coverage.
DATES = ["2027-01-29", "2027-02-01", "2027-02-02", "2027-02-03", "2027-02-04", "2027-02-05",
         "2027-02-10", "2027-02-11", "2027-02-12", "2027-02-19", "2027-02-22", "2027-02-24"]
MARKETS = ["XTKS", "XHKG", "XKRX", "XTAI"]
NOT_SIMULATED = {("XHKG", "2027-02-05")}       # HKEX half day: the simulator models full sessions only
BROKERS = plant.BROKERS
INPUT_NOTES = [
    "SYNTHETIC data: simulated trades, FICTIONAL brokers and commission rates.",
    "Executions are the truth for quantity, price, side and executing broker; settlement dates come from the "
    "market calendar; commission from the broker's schedule.",
    "cash_impact_local is in the trade's currency: positive = the wrong record would make us pay more or "
    "receive less; negative = pay less or receive more.",
    "For missing_fill and duplicate_fill, values are the number of times the execution is booked.",
]


def _orders(rng, con, date, tickers, seed):
    sess = {}
    for mic, phase, start, end in con.execute("SELECT exchange_mic, phase, start_local, end_local FROM sessions").fetchall():
        if phase == "CONTINUOUS":
            sess.setdefault(mic, []).append((start, end))
    n = rng.randint(15, 22)
    for i in range(n):
        t = rng.choice(tickers)
        mic, adv, lot = con.execute("""SELECT s.exchange_mic, p.adv_shares, s.lot_size FROM securities s
                                       JOIN sim_params p USING (ticker) WHERE ticker = ?""", [t]).fetchone()
        side = rng.choice(["BUY", "BUY", "SELL", "SELL", "SELL_SHORT", "BUY_TO_COVER"])
        algo = rng.choice(["VWAP", "VWAP", "TWAP", "POV", "CLOSE"])
        qty = max(lot, int(adv * rng.uniform(0.003, 0.02) // lot) * lot)
        order = dict(order_id=f"R{seed}-{i + 1:02d}", ticker=t, side=side, quantity=qty, algo=algo,
                     broker=rng.choice(BROKERS),
                     max_participation_pct=rng.choice([None, 10, 15, 20]) if algo != "CLOSE" else None)
        if algo in ("VWAP", "TWAP", "POV") and rng.random() < 0.5:
            start, end = rng.choice(sess[mic])
            h0, h1 = int(start[:2]), int(end[:2])
            if h1 - h0 >= 2:
                s = rng.randint(h0 + 1, h1 - 1)
                order["start_time"], order["end_time"] = f"{s:02d}:00", f"{min(s + rng.choice([1, 2]), h1):02d}:00"
        execute(con, order, date, seed=seed)


def _order_facts(con, order_ids):
    """Every ID, number and date that appears in an order's records: what a message may cite."""
    out = {}
    for oid in order_ids:
        vals = set()
        for table in ("executions", "blotter_orders", "blotter_execs", "broker_lines", "broker_confirms"):
            cur = con.execute(f"SELECT * FROM {table} WHERE order_id = ?", [oid])
            cols = [d[0] for d in cur.description]
            for row in cur.fetchall():
                for c, v in zip(cols, row):
                    if v is not None and c not in ("ts_local", "ts_utc"):
                        vals.add(str(v))
        execs = [r[0] for r in con.execute("SELECT exec_id FROM executions WHERE order_id = ?", [oid]).fetchall()]
        out[oid] = dict(exec_ids=sorted(execs), values=sorted(vals))
    return out


def _plan(rng, seed):
    """Which break types, on which side, for this scenario (balanced across a set by seed)."""
    k = rng.randint(4, 6)
    start = (seed * 5) % len(TYPES)
    types = [TYPES[(start + j) % len(TYPES)] for j in range(k)]
    plan = []
    for t in types:
        side = "broker" if t in plant.BROKER_ONLY else "internal" if t in plant.INTERNAL_ONLY else \
            ("broker" if rng.random() < 0.6 else "internal")
        plan.append((t, side))
    return plan


def build_scenario(seed):
    rng = random.Random(seed * 104729)
    con = build(":memory:")
    date = None
    for d in rng.sample(DATES, len(DATES)):
        mkts = [m for m in MARKETS if is_trading_day(con, m, d) and (m, d) not in NOT_SIMULATED]
        if len(mkts) >= 2:
            date, markets = dt.date.fromisoformat(d), mkts
            break
    for m in markets:
        settlement_date(con, m, date)            # raises if any calendar doesn't cover it
    universe = [t for (t,) in con.execute("""SELECT ticker FROM securities JOIN sim_params USING (ticker)
                                             WHERE exchange_mic IN (SELECT unnest(?)) ORDER BY ticker""",
                                          [markets]).fetchall()]
    tickers = rng.sample(universe, min(len(universe), rng.randint(8, 12)))
    simulate(con, tickers, [date], seed=seed)
    _orders(rng, con, date, tickers, seed)
    ids = build_books(con, date)

    # traps first (they change all sources consistently, or something never compared)
    pool = ids[:]
    rng.shuffle(pool)
    traps = []
    for name in ("twin_executions", "split_lines", "rounded_average", "false_remark"):
        for oid in pool:
            t = plant.TRAPS[name](con, rng, oid)
            if t:
                traps.append(t)
                break
    # ensure a BUY_TO_COVER order exists as a trap (never a break)
    btc = [oid for oid in ids if con.execute("SELECT side FROM blotter_orders WHERE order_id = ?", [oid]).fetchone()[0] == "BUY_TO_COVER"]
    if btc:
        traps.append(dict(trap="buy_to_cover", order_id=btc[0]))

    # breaks: one order per break, plus sometimes a settlement-date break on the same order
    expected, used = [], set()
    for t, side in _plan(rng, seed):
        def ok(oid):
            if oid in used:
                return False
            o = plant.Order(con, oid)
            if t == "short_marking" and o.side not in ("SELL", "SELL_SHORT"):
                return False
            if t in ("quantity", "price", "duplicate_fill") and not plant._single_line_execs(con, o):
                return False
            if t == "missing_fill" and side == "broker" and not plant._single_line_execs(con, o):
                return False
            if t == "missing_fill" and len(o.execs) < 2:
                return False                      # keep at least one execution on each side
            return True
        cands = [oid for oid in pool if ok(oid)]
        if not cands:
            continue
        oid = rng.choice(cands)
        used.add(oid)
        if t == "wrong_broker" and rng.random() < 0.3:
            other = [x for x in cands if x != oid and plant.Order(con, x).broker != plant.Order(con, oid).broker]
            if other:
                used.add(other[0])
                expected += plant.plant_swap(con, rng, oid, other[0])
                continue
        e = plant.PLANTERS[t](con, rng, oid, side)
        expected.append(e)
        if side == "broker" and rng.random() < 0.3:
            traps.append(plant.remark_on_break(con, oid, plant.Order(con, oid).broker, e))
        if t not in ("settlement_date",) and rng.random() < 0.2:
            expected.append(plant.plant_settlement_date(con, rng, oid, rng.choice(["broker", "internal"])))
    found = find_breaks(con, date)
    return dict(seed=seed, trade_date=str(date), markets=markets,
                input=_recon_input(con, date, ids, found), raw_input=_raw_input(con, date, ids, markets),
                truth=dict(trade_date=str(date), breaks=expected, traps=traps, orders=_order_facts(con, ids),
                           n_orders=len(ids)),
                matcher=found)


def _recon_input(con, date, ids, found):
    remarks = dict(con.execute("SELECT order_id, remark FROM broker_confirms WHERE remark IS NOT NULL").fetchall())
    brk = []
    for n, b in enumerate(found, 1):
        exec_broker = con.execute("SELECT broker FROM executions WHERE order_id = ? LIMIT 1", [b["order_id"]]).fetchone()[0]
        brk.append(dict(break_ref=f"B{n:02d}", order_id=b["order_id"], exec_id=b["exec_id"], ticker=b["ticker"],
                        currency=b["currency"], executing_broker=exec_broker, break_type=b["break_type"],
                        wrong_side=b["wrong_side"], field=b["field"], our_value=b["our_value"],
                        broker_value=b["broker_value"], correct_value=b["correct_value"],
                        cash_impact_local=b["cash_impact_local"], compliance_relevant=b["compliance_relevant"],
                        broker_remark=remarks.get(b["order_id"])))
    return dict(notes=INPUT_NOTES, trade_date=str(date), orders_reconciled=len(ids),
                orders_with_breaks=len({b["order_id"] for b in found}), breaks=brk)


def _rows(con, sql, args=()):
    cur = con.execute(sql, list(args))
    cols = [d[0] for d in cur.description]
    out = []
    for r in cur.fetchall():
        out.append({c: (str(v) if isinstance(v, (dt.date, dt.datetime)) else v) for c, v in zip(cols, r)})
    return out


def _raw_input(con, date, ids, markets):
    """Everything the model needs to find the breaks itself (model-only ablation)."""
    ccys = sorted({r[0] for r in con.execute("SELECT DISTINCT currency FROM blotter_orders").fetchall()})
    window_end = date + dt.timedelta(days=14)
    cal = {}
    for m in markets:
        cycle = con.execute("SELECT cycle_days FROM settlement_cycles WHERE exchange_mic = ?", [m]).fetchone()[0]
        hol = _rows(con, """SELECT date, name, closed_for FROM market_holidays WHERE exchange_mic = ?
                            AND date BETWEEN ? AND ? ORDER BY date""", [m, date, window_end])
        cal[m] = dict(settlement_cycle_days=cycle, holidays_next_14_days=hol)
    brokers = {}
    for b in BROKERS:
        lines = _rows(con, "SELECT order_id, exec_id, line_no, quantity, price, ts_utc FROM broker_lines WHERE broker = ? ORDER BY order_id, exec_id, line_no", [b])
        confs = _rows(con, """SELECT order_id, ticker, side, quantity, avg_price, gross, commission, trade_date,
                              settlement_date, currency, remark FROM broker_confirms WHERE broker = ? ORDER BY order_id""", [b])
        if lines or confs:
            brokers[b] = dict(execution_lines=lines, confirms=confs)
    return dict(
        notes=INPUT_NOTES[:2] + [
            "Tolerances: quantity exact; execution price compared at 4 decimals; commission within 1 minor currency "
            "unit (JPY 1, HKD 0.01, KRW 1, TWD 0.01); settlement date exact.",
            "Never breaks: timestamps (broker files are in UTC); a broker reporting one exec_id on several lines "
            "(different line_no) if the totals match; two different exec_ids with identical quantity and price; "
            "BUY vs BUY_TO_COVER; average prices (never compared).",
            "Settlement date = trade date + cycle, counted in settlement days: weekdays that are not "
            "'trading_and_settlement' holidays ('trading_only' days count as settlement days).",
            "Commission = max(rate_bps x gross / 10000, minimum), rounded half-up to the minor unit; gross = "
            "quantity x average price, rounded to the minor unit; average price = volume-weighted, 4 decimals.",
        ],
        trade_date=str(date),
        securities={t: dict(market=m, currency=c, lot_size=l) for t, m, c, l in con.execute(
            "SELECT ticker, exchange_mic, currency, lot_size FROM securities WHERE ticker IN (SELECT DISTINCT ticker FROM blotter_orders)").fetchall()},
        settlement_calendars=cal,
        commission_schedule=_rows(con, "SELECT broker, currency, rate_bps, minimum FROM commission_schedule WHERE currency IN (SELECT unnest(?)) ORDER BY broker, currency", [ccys]),
        executions=_rows(con, "SELECT exec_id, order_id, broker, side, quantity, price, ts_local FROM executions ORDER BY exec_id"),
        blotter_orders=_rows(con, "SELECT order_id, ticker, side, broker, trade_date, settlement_date, currency, commission FROM blotter_orders ORDER BY order_id"),
        blotter_execs=_rows(con, "SELECT order_id, exec_id, quantity, price FROM blotter_execs ORDER BY order_id, exec_id"),
        broker_files=brokers,
    )

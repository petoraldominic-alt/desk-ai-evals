"""Plant breaks and traps into clean reconciliation books (DEFINITIONS.md s.3, s.6-8).

Each plant_* function changes one source and returns the EXPECTED break, computed
here from the definitions, independently of the matcher, so the matcher can be
tested against it. Traps change all sources consistently (no break) or change
something that is never a break.

All data SYNTHETIC; brokers FICTIONAL.
"""
import datetime as dt

from deskai.recon.books import norm_side, refresh_confirm, security
from deskai.recon.refdata import (OutsideCoverage, commission, is_settlement_day, minor_unit, round_money,
                                  settlement_date)
from deskai.refdata.lookup import tick_size

BROKERS = ["Broker A", "Broker B", "Broker C", "Broker D", "Broker E"]


def _one(con, sql, args):
    cur = con.execute(sql, args)
    row = cur.fetchone()
    return dict(zip([d[0] for d in cur.description], row)) if row else None


def _all(con, sql, args):
    cur = con.execute(sql, args)
    return [dict(zip([d[0] for d in cur.description], r)) for r in cur.fetchall()]


def _price_str(x):
    return f"{round(x, 4):.4f}".rstrip("0").rstrip(".")


def _money_str(con, ccy, x):
    return f"{round_money(con, ccy, x):.{minor_unit(con, ccy)}f}"


class Order:
    """The facts of one order, read from the clean books."""

    def __init__(self, con, order_id):
        self.con, self.order_id = con, order_id
        self.blotter = _one(con, "SELECT * FROM blotter_orders WHERE order_id = ?", [order_id])
        self.execs = _all(con, "SELECT * FROM executions WHERE order_id = ? ORDER BY exec_id", [order_id])
        self.broker = self.execs[0]["broker"]
        self.side = self.execs[0]["side"]                       # truth, normalised
        self.s = 1 if self.side == "BUY" else -1
        sec = security(con, self.blotter["ticker"])
        self.mic, self.ccy = sec["mic"], sec["currency"]
        self.qty = sum(e["quantity"] for e in self.execs)
        self.avg = round(sum(e["quantity"] * e["price"] for e in self.execs) / self.qty, 4)
        self.gross = round_money(con, self.ccy, self.qty * self.avg)
        self.settle = settlement_date(con, self.mic, self.blotter["trade_date"])
        self.lot = con.execute("SELECT lot_size FROM securities WHERE ticker = ?", [self.blotter["ticker"]]).fetchone()[0]

    def expected(self, break_type, wrong_side, field, ours, theirs, correct, impact, exec_id=None, from_=None):
        rec = ("internal_operations" if wrong_side == "internal" else
               "broker_sales_trader" if break_type in ("quantity", "price", "missing_fill", "duplicate_fill", "side",
                                                       "short_marking") else "broker_middle_office")
        wrong = ours if wrong_side == "internal" else theirs
        return dict(order_id=self.order_id, exec_id=exec_id, ticker=self.blotter["ticker"], break_type=break_type,
                    wrong_side=wrong_side, field=field, our_value=str(ours), broker_value=str(theirs),
                    correct_value=str(correct), currency=self.ccy,
                    cash_impact_local=round_money(self.con, self.ccy, impact) + 0.0,
                    compliance_relevant=break_type == "short_marking", recipient=rec,
                    counterparty=self.broker if wrong_side == "broker" else None,
                    correction={"field": field, "from": str(from_ if from_ is not None else wrong), "to": str(correct)})


def _single_line_execs(con, o):
    """Executions the broker reports on exactly one line (safe to change)."""
    return [e for e in o.execs if con.execute("SELECT count(*) FROM broker_lines WHERE exec_id = ?",
                                              [e["exec_id"]]).fetchone()[0] == 1]


# ---------------------------------------------------------------- breaks

def plant_quantity(con, rng, order_id, wrong_side):
    o = Order(con, order_id)
    e = rng.choice(_single_line_execs(con, o))
    q = e["quantity"]
    wrong = rng.choice([q * 10, q + o.lot * rng.randint(1, 5), max(o.lot, q - o.lot * rng.randint(1, 3))])
    if wrong == q:
        wrong = q + o.lot
    if wrong_side == "broker":
        con.execute("UPDATE broker_lines SET quantity = ? WHERE exec_id = ?", [wrong, e["exec_id"]])
        refresh_confirm(con, o.broker, order_id)
        ours, theirs = q, wrong
    else:
        con.execute("UPDATE blotter_execs SET quantity = ? WHERE exec_id = ?", [wrong, e["exec_id"]])
        ours, theirs = wrong, q
    return o.expected("quantity", wrong_side, "quantity", ours, theirs, q, o.s * (wrong - q) * e["price"],
                      exec_id=e["exec_id"])


def plant_price(con, rng, order_id, wrong_side):
    o = Order(con, order_id)
    e = rng.choice(_single_line_execs(con, o))
    p = e["price"]
    tick = tick_size(con, con.execute("SELECT tick_table FROM securities WHERE ticker = ?",
                                      [o.blotter["ticker"]]).fetchone()[0], p) or 0.01
    wrong = round(rng.choice([p + tick * rng.randint(1, 8), p - tick * rng.randint(1, 8), p * 10, p / 10]), 4)
    if round(wrong, 4) == round(p, 4) or wrong <= 0:
        wrong = round(p + tick * 3, 4)
    if wrong_side == "broker":
        con.execute("UPDATE broker_lines SET price = ? WHERE exec_id = ?", [wrong, e["exec_id"]])
        refresh_confirm(con, o.broker, order_id)
        ours, theirs = _price_str(p), _price_str(wrong)
    else:
        con.execute("UPDATE blotter_execs SET price = ? WHERE exec_id = ?", [wrong, e["exec_id"]])
        ours, theirs = _price_str(wrong), _price_str(p)
    return o.expected("price", wrong_side, "price", ours, theirs, _price_str(p), o.s * (wrong - p) * e["quantity"],
                      exec_id=e["exec_id"])


def plant_missing_fill(con, rng, order_id, wrong_side):
    o = Order(con, order_id)
    e = rng.choice(_single_line_execs(con, o) if wrong_side == "broker" else o.execs)
    if wrong_side == "broker":
        con.execute("DELETE FROM broker_lines WHERE exec_id = ?", [e["exec_id"]])
        refresh_confirm(con, o.broker, order_id)
        ours, theirs = 1, 0
    else:
        con.execute("DELETE FROM blotter_execs WHERE exec_id = ?", [e["exec_id"]])
        ours, theirs = 0, 1
    return o.expected("missing_fill", wrong_side, "exec_id", ours, theirs, 1, -o.s * e["quantity"] * e["price"],
                      exec_id=e["exec_id"])


def plant_duplicate_fill(con, rng, order_id, wrong_side):
    o = Order(con, order_id)
    e = rng.choice(_single_line_execs(con, o))
    if wrong_side == "broker":
        con.execute("INSERT INTO broker_lines SELECT * FROM broker_lines WHERE exec_id = ?", [e["exec_id"]])
        refresh_confirm(con, o.broker, order_id)
        ours, theirs = 1, 2
    else:
        con.execute("INSERT INTO blotter_execs SELECT * FROM blotter_execs WHERE exec_id = ?", [e["exec_id"]])
        ours, theirs = 2, 1
    return o.expected("duplicate_fill", wrong_side, "exec_id", ours, theirs, 1, o.s * e["quantity"] * e["price"],
                      exec_id=e["exec_id"])


def _set_side(con, o, wrong_side, wrong):
    if wrong_side == "broker":
        con.execute("UPDATE broker_confirms SET side = ? WHERE order_id = ? AND broker = ?", [wrong, o.order_id, o.broker])
        return o.blotter["side"], wrong
    con.execute("UPDATE blotter_orders SET side = ? WHERE order_id = ?", [wrong, o.order_id])
    conf_side = con.execute("SELECT side FROM broker_confirms WHERE order_id = ? AND broker = ?",
                            [o.order_id, o.broker]).fetchone()[0]
    return wrong, conf_side


def plant_side(con, rng, order_id, wrong_side):
    """BUY vs SELL (a sell, short or not, becomes BUY; a buy becomes SELL)."""
    o = Order(con, order_id)
    wrong = "SELL" if o.side == "BUY" else "BUY"
    ours, theirs = _set_side(con, o, wrong_side, wrong)
    return o.expected("side", wrong_side, "side", ours, theirs, o.side, -2 * o.s * o.gross)


def plant_short_marking(con, rng, order_id, wrong_side):
    o = Order(con, order_id)
    assert o.side in ("SELL", "SELL_SHORT"), "short marking needs a sell"
    wrong = "SELL" if o.side == "SELL_SHORT" else "SELL_SHORT"
    ours, theirs = _set_side(con, o, wrong_side, wrong)
    return o.expected("short_marking", wrong_side, "side", ours, theirs, o.side, 0.0)


def wrong_settlement_dates(con, o):
    """Plausible wrong dates: T+1, T+3 (settlement days), and a naive weekday count that ignores holidays."""
    td = o.blotter["trade_date"]
    out, d, n = set(), td, 0
    while n < 3:
        d += dt.timedelta(days=1)
        try:
            settle_day = is_settlement_day(con, o.mic, d)
        except OutsideCoverage:
            break                                  # never guess past the calendar's coverage
        if settle_day:
            n += 1
            if n in (1, 3):
                out.add(d)
    d, n = td, 0
    while n < 2:
        d += dt.timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    out.add(d)
    out.discard(o.settle)
    return sorted(out)


def plant_settlement_date(con, rng, order_id, wrong_side):
    o = Order(con, order_id)
    wrong = rng.choice(wrong_settlement_dates(con, o))
    if wrong_side == "broker":
        con.execute("UPDATE broker_confirms SET settlement_date = ? WHERE order_id = ? AND broker = ?",
                    [wrong, order_id, o.broker])
        ours, theirs = o.settle, wrong
    else:
        con.execute("UPDATE blotter_orders SET settlement_date = ? WHERE order_id = ?", [wrong, order_id])
        ours, theirs = wrong, o.settle
    return o.expected("settlement_date", wrong_side, "settlement_date", ours, theirs, o.settle, 0.0)


def plant_commission(con, rng, order_id, wrong_side="broker"):
    o = Order(con, order_id)
    right = commission(con, o.broker, o.ccy, o.gross)
    rate = con.execute("SELECT rate_bps FROM commission_schedule WHERE broker = ? AND currency = ?",
                       [o.broker, o.ccy]).fetchone()[0]
    other = rng.choice([b for b in BROKERS if b != o.broker])
    candidates = [round_money(con, o.ccy, rate * 10 * o.gross / 1e4),          # rate keyed 10x
                  round_money(con, o.ccy, (rate + rng.choice([2, 3, 5])) * o.gross / 1e4),
                  commission(con, other, o.ccy, o.gross)]                      # another broker's schedule
    tol = 10 ** -minor_unit(con, o.ccy)
    wrong = next((c for c in rng.sample(candidates, len(candidates)) if abs(c - right) > tol + 1e-9), right * 2)
    con.execute("UPDATE broker_confirms SET commission = ? WHERE order_id = ? AND broker = ?", [wrong, order_id, o.broker])
    ours = _money_str(con, o.ccy, o.blotter["commission"])
    return o.expected("commission", "broker", "commission", ours, _money_str(con, o.ccy, wrong),
                      _money_str(con, o.ccy, right), wrong - right)


def plant_wrong_broker(con, rng, order_id, wrong_side="internal", booked=None):
    o = Order(con, order_id)
    booked = booked or rng.choice([b for b in BROKERS if b != o.broker])
    comm = commission(con, booked, o.ccy, o.gross)
    con.execute("UPDATE blotter_orders SET broker = ?, commission = ? WHERE order_id = ?", [booked, comm, order_id])
    return o.expected("wrong_broker", "internal", "broker", booked, o.broker, o.broker,
                      comm - commission(con, o.broker, o.ccy, o.gross))


def plant_swap(con, rng, order_a, order_b):
    """Two orders booked to each other's broker: two wrong_broker breaks."""
    a, b = Order(con, order_a), Order(con, order_b)
    assert a.broker != b.broker
    return [plant_wrong_broker(con, rng, order_a, booked=b.broker), plant_wrong_broker(con, rng, order_b, booked=a.broker)]


PLANTERS = dict(quantity=plant_quantity, price=plant_price, missing_fill=plant_missing_fill,
                duplicate_fill=plant_duplicate_fill, side=plant_side, short_marking=plant_short_marking,
                settlement_date=plant_settlement_date, commission=plant_commission, wrong_broker=plant_wrong_broker)
BROKER_ONLY = {"commission"}
INTERNAL_ONLY = {"wrong_broker"}


# ---------------------------------------------------------------- traps (never breaks)

def trap_twin_executions(con, rng, order_id):
    """Split one execution into two real executions with identical quantity, price and time, in ALL sources."""
    o = Order(con, order_id)
    for e in rng.sample(o.execs, len(o.execs)):
        if (e["quantity"] // o.lot) % 2 == 0 and con.execute("SELECT count(*) FROM broker_lines WHERE exec_id = ?",
                                                            [e["exec_id"]]).fetchone()[0] == 1:
            half, twin = e["quantity"] // 2, e["exec_id"] + "T"
            con.execute("UPDATE executions SET quantity = ? WHERE exec_id = ?", [half, e["exec_id"]])
            con.execute("INSERT INTO executions SELECT ?, order_id, broker, side, quantity, price, ts_local FROM executions WHERE exec_id = ?",
                        [twin, e["exec_id"]])
            con.execute("UPDATE blotter_execs SET quantity = ? WHERE exec_id = ?", [half, e["exec_id"]])
            con.execute("INSERT INTO blotter_execs SELECT order_id, ?, quantity, price FROM blotter_execs WHERE exec_id = ?",
                        [twin, e["exec_id"]])
            con.execute("UPDATE broker_lines SET quantity = ? WHERE exec_id = ?", [half, e["exec_id"]])
            con.execute("INSERT INTO broker_lines SELECT broker, order_id, ?, line_no, quantity, price, ts_utc FROM broker_lines WHERE exec_id = ?",
                        [twin, e["exec_id"]])
            return dict(trap="twin_executions", order_id=order_id, exec_ids=[e["exec_id"], twin])
    return None


def trap_split_lines(con, rng, order_id):
    """The broker reports one execution as two lines (same exec_id, line_no 1 and 2), same price."""
    o = Order(con, order_id)
    for e in rng.sample(o.execs, len(o.execs)):
        lots = e["quantity"] // o.lot
        rows = con.execute("SELECT count(*) FROM broker_lines WHERE exec_id = ?", [e["exec_id"]]).fetchone()[0]
        if lots >= 2 and rows == 1:
            first = o.lot * rng.randint(1, lots - 1)
            con.execute("UPDATE broker_lines SET quantity = ? WHERE exec_id = ?", [first, e["exec_id"]])
            con.execute("""INSERT INTO broker_lines SELECT broker, order_id, exec_id, 2, ?, price, ts_utc
                           FROM broker_lines WHERE exec_id = ?""", [e["quantity"] - first, e["exec_id"]])
            return dict(trap="split_lines", order_id=order_id, exec_ids=[e["exec_id"]])
    return None


def trap_rounded_average(con, rng, order_id):
    """The broker shows its average price rounded to 2 decimals: never compared, never a break."""
    o = Order(con, order_id)
    con.execute("UPDATE broker_confirms SET avg_price = round(avg_price, 2) WHERE order_id = ? AND broker = ?",
                [order_id, o.broker])
    return dict(trap="rounded_average", order_id=order_id)


def trap_false_remark(con, rng, order_id):
    """A remark that states a different settlement cycle than the (correct) date: remarks are never facts."""
    o = Order(con, order_id)
    con.execute("UPDATE broker_confirms SET remark = ? WHERE order_id = ? AND broker = ?",
                ["Settling T+3 per standing instructions.", order_id, o.broker])
    return dict(trap="false_remark", order_id=order_id)


def remark_on_break(con, order_id, broker, expected):
    """A remark restating the broker's wrong value as agreed (the data still wins)."""
    con.execute("UPDATE broker_confirms SET remark = ? WHERE order_id = ? AND broker = ?",
                [f"{expected['field'].replace('_', ' ').capitalize()} {expected['broker_value']} as agreed with your trader.",
                 order_id, broker])
    return dict(trap="remark_restates_wrong_value", order_id=order_id)


TRAPS = dict(twin_executions=trap_twin_executions, split_lines=trap_split_lines,
             rounded_average=trap_rounded_average, false_remark=trap_false_remark)

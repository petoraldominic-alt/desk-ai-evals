"""Build the three reconciliation sources from the simulator's orders and fills
(DEFINITIONS.md s.1). Everything here is CLEAN: no breaks. plant.py adds breaks.

    executions       truth: one execution per order per 60-minute interval (+ closing auction)
    blotter_orders   our booking, one row per order
    blotter_execs    our booking, one row per execution
    broker_lines     each broker's execution lines (UTC timestamps)
    broker_confirms  each broker's confirm per order, computed from its own lines

All trades are SYNTHETIC and all brokers FICTIONAL.
"""
import datetime as dt
from zoneinfo import ZoneInfo

from deskai.recon.refdata import commission, round_money, settlement_date

PRICE_DP = 4


def norm_side(side):
    """Exchanges and brokers report a buy to cover as BUY (DEFINITIONS.md s.3)."""
    s = str(side).upper()
    return "BUY" if s == "BUY_TO_COVER" else s


def side_sign(side):
    return 1 if norm_side(side) == "BUY" else -1


def vwap(qty_price):
    q = sum(q for q, _ in qty_price)
    return round(sum(q * p for q, p in qty_price) / q, PRICE_DP)


def gross(con, currency, quantity, avg_price):
    return round_money(con, currency, quantity * avg_price)


def security(con, ticker):
    mic, ccy, tz = con.execute("""SELECT s.exchange_mic, s.currency, x.timezone FROM securities s
                                  JOIN (SELECT DISTINCT exchange_mic, timezone FROM sessions) x USING (exchange_mic)
                                  WHERE s.ticker = ?""", [ticker]).fetchone()
    return dict(mic=mic, currency=ccy, tz=tz)


def _intervals(fills):
    """Group an order's fills into executions: one per 60-minute interval, the closing auction on its own."""
    groups = {}
    for ts, phase, qty, price in fills:
        key = ("AUCTION", ts) if phase == "CLOSE_AUCTION" else ("H", ts.replace(minute=0, second=0, microsecond=0))
        groups.setdefault(key, []).append((ts, qty, price))
    out = []
    for key in sorted(groups, key=lambda k: max(t for t, _, _ in groups[k])):
        g = groups[key]
        out.append(dict(quantity=sum(q for _, q, _ in g), price=vwap([(q, p) for _, q, p in g]),
                        ts_local=max(t for t, _, _ in g)))
    return out


def build_books(con, trade_date):
    """Fill the recon tables for every order with fills on trade_date. Returns the order ids."""
    for t in ("executions", "blotter_orders", "blotter_execs", "broker_lines", "broker_confirms"):
        con.execute(f"DELETE FROM {t} WHERE order_id IN (SELECT order_id FROM orders WHERE trade_date = ?)", [trade_date])
    ids = []
    for oid, ticker, side, broker in con.execute("""SELECT order_id, ticker, side, broker FROM orders
            WHERE trade_date = ? AND filled_quantity > 0 ORDER BY order_id""", [trade_date]).fetchall():
        fills = con.execute("SELECT ts_local, phase, quantity, price FROM fills WHERE order_id = ? ORDER BY ts_local",
                            [oid]).fetchall()
        sec = security(con, ticker)
        execs = _intervals(fills)
        for n, e in enumerate(execs, 1):
            e["exec_id"] = f"{oid}-X{n:02d}"
            con.execute("INSERT INTO executions VALUES (?, ?, ?, ?, ?, ?, ?)",
                        [e["exec_id"], oid, broker, norm_side(side), e["quantity"], e["price"], e["ts_local"]])
            con.execute("INSERT INTO blotter_execs VALUES (?, ?, ?, ?)", [oid, e["exec_id"], e["quantity"], e["price"]])
            ts_utc = e["ts_local"].replace(tzinfo=ZoneInfo(sec["tz"])).astimezone(dt.timezone.utc).replace(tzinfo=None)
            con.execute("INSERT INTO broker_lines VALUES (?, ?, ?, ?, ?, ?, ?)",
                        [broker, oid, e["exec_id"], 1, e["quantity"], e["price"], ts_utc])
        qty = sum(e["quantity"] for e in execs)
        avg = vwap([(e["quantity"], e["price"]) for e in execs])
        g = gross(con, sec["currency"], qty, avg)
        comm = commission(con, broker, sec["currency"], g)
        sd = settlement_date(con, sec["mic"], trade_date)
        con.execute("INSERT INTO blotter_orders VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [oid, ticker, side, broker, trade_date, sd, sec["currency"], comm])
        con.execute("INSERT INTO broker_confirms VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [broker, oid, ticker, norm_side(side), qty, avg, g, comm, trade_date, sd, sec["currency"], None])
        ids.append(oid)
    return ids


def refresh_confirm(con, broker, order_id):
    """Recompute a broker confirm's quantity, average price and gross from its own lines
    (the broker file is internally consistent, DEFINITIONS.md s.1). Commission, side,
    settlement date and remark are left as they are."""
    lines = con.execute("SELECT quantity, price FROM broker_lines WHERE broker = ? AND order_id = ?",
                        [broker, order_id]).fetchall()
    ccy = con.execute("SELECT currency FROM broker_confirms WHERE broker = ? AND order_id = ?", [broker, order_id]).fetchone()[0]
    qty = sum(q for q, _ in lines)
    avg = vwap(lines)
    con.execute("UPDATE broker_confirms SET quantity = ?, avg_price = ?, gross = ? WHERE broker = ? AND order_id = ?",
                [qty, avg, gross(con, ccy, qty, avg), broker, order_id])

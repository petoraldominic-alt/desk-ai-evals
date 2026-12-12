"""Three-way reconciliation: blotter and broker files against the executions, which
are the truth (DEFINITIONS.md). Code finds every break and computes every number;
the AI only explains them.

    find_breaks(con, trade_date) -> list of break dicts (DEFINITIONS.md s.6-8)
"""
from deskai.recon.books import gross, norm_side, security, side_sign
from deskai.recon.refdata import commission, minor_unit, round_money, settlement_date

EXECUTION_TYPES = ("quantity", "price", "missing_fill", "duplicate_fill")
BROKER_SALES = ("quantity", "price", "missing_fill", "duplicate_fill", "side", "short_marking")


def recipient(break_type, wrong_side):
    if wrong_side == "internal":
        return "internal_operations"
    return "broker_sales_trader" if break_type in BROKER_SALES else "broker_middle_office"


def side_break_type(a, b):
    """SELL vs SELL_SHORT is short marking; any other side difference is a side break."""
    return "short_marking" if {norm_side(a), norm_side(b)} == {"SELL", "SELL_SHORT"} else "side"


def fmt_price(x):
    return f"{round(x, 4):.4f}".rstrip("0").rstrip(".")


def fmt_money(con, ccy, x):
    mu = minor_unit(con, ccy)
    return f"{round_money(con, ccy, x):.{mu}f}"


def _rows(con, sql, args):
    cur = con.execute(sql, args)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _break(con, order, ccy, exec_broker, break_type, wrong_side, field, ours, theirs, correct, impact,
           exec_id=None, from_=None):
    wrong = ours if wrong_side == "internal" else theirs
    return dict(trade_date=str(order["trade_date"]), order_id=order["order_id"], exec_id=exec_id,
                ticker=order["ticker"], break_type=break_type, wrong_side=wrong_side, field=field,
                our_value=str(ours), broker_value=str(theirs), correct_value=str(correct), currency=ccy,
                cash_impact_local=round_money(con, ccy, impact) + 0.0,
                compliance_relevant=break_type == "short_marking",
                recipient=recipient(break_type, wrong_side),
                counterparty=exec_broker if wrong_side == "broker" else None,
                correction=dict(field=field, **{"from": str(from_ if from_ is not None else wrong)}, to=str(correct)))


def _by_exec(rows, key=("exec_id",)):
    """exec_id -> list of rows; for broker lines, duplicates are repeated (exec_id, line_no)."""
    out = {}
    for r in rows:
        out.setdefault(r["exec_id"], []).append(r)
    return out


def find_breaks(con, trade_date):
    breaks = []
    orders = _rows(con, "SELECT * FROM blotter_orders WHERE trade_date = ? ORDER BY order_id", [trade_date])
    for bo in orders:
        oid = bo["order_id"]
        execs = _rows(con, "SELECT * FROM executions WHERE order_id = ? ORDER BY exec_id", [oid])
        if not execs:
            continue
        sec = security(con, bo["ticker"])
        ccy = sec["currency"]
        exec_broker, true_side = execs[0]["broker"], execs[0]["side"]
        s = side_sign(true_side)
        conf = _rows(con, "SELECT * FROM broker_confirms WHERE order_id = ? AND broker = ?", [oid, exec_broker])
        conf = conf[0] if conf else None
        lines = _rows(con, "SELECT * FROM broker_lines WHERE order_id = ? AND broker = ? ORDER BY exec_id, line_no",
                      [oid, exec_broker])
        bex = _rows(con, "SELECT * FROM blotter_execs WHERE order_id = ? ORDER BY exec_id", [oid])
        true_qty = sum(e["quantity"] for e in execs)
        true_avg = round(sum(e["quantity"] * e["price"] for e in execs) / true_qty, 4)
        true_gross = gross(con, ccy, true_qty, true_avg)
        mk = lambda *a, **k: _break(con, bo, ccy, exec_broker, *a, **k)  # noqa: E731

        # wrong broker (our booking)
        if bo["broker"] != exec_broker:
            imp = commission(con, bo["broker"], ccy, true_gross) - commission(con, exec_broker, ccy, true_gross)
            breaks.append(mk("wrong_broker", "internal", "broker", bo["broker"], exec_broker, exec_broker, imp))

        # side / short marking, each source against the executions
        for src, val in (("internal", bo["side"]), ("broker", conf["side"] if conf else None)):
            if val is not None and norm_side(val) != true_side:
                bt = side_break_type(val, true_side)
                imp = 0.0 if bt == "short_marking" else -2 * s * true_gross
                ours = bo["side"]
                theirs = conf["side"] if conf else ""
                breaks.append(mk(bt, src, "side", ours, theirs, true_side, imp))

        # execution level, each source
        b_by = _by_exec(bex)
        k_by = {}
        for ln in lines:
            k_by.setdefault(ln["exec_id"], {}).setdefault(ln["line_no"], []).append(ln)
        for e in execs:
            xid, q, p = e["exec_id"], e["quantity"], e["price"]
            b_rows = b_by.get(xid, [])
            k_lines = k_by.get(xid, {})
            b_count = len(b_rows)
            k_count = max((len(v) for v in k_lines.values()), default=0)
            for src, count in (("internal", b_count), ("broker", k_count)):
                if count == 0:
                    breaks.append(mk("missing_fill", src, "exec_id", b_count, k_count, 1, -s * q * p, exec_id=xid))
                elif count > 1:
                    breaks.append(mk("duplicate_fill", src, "exec_id", b_count, k_count, 1, (count - 1) * s * q * p,
                                     exec_id=xid))
            # quantity and price, comparing one copy of each booking
            b_one = b_rows[0] if b_rows else None
            k_one = [v[0] for v in k_lines.values()]          # one row per line_no
            b_q, b_p = (b_one["quantity"], round(b_one["price"], 4)) if b_one else (None, None)
            if k_one:
                k_q = sum(r["quantity"] for r in k_one)
                k_p = round(sum(r["quantity"] * r["price"] for r in k_one) / k_q, 4)
            else:
                k_q = k_p = None
            for src, qq in (("internal", b_q), ("broker", k_q)):
                if qq is not None and qq != q:
                    breaks.append(mk("quantity", src, "quantity", b_q if b_q is not None else "", k_q if k_q is not None else "",
                                     q, s * (qq - q) * p, exec_id=xid))
            for src, pp in (("internal", b_p), ("broker", k_p)):
                if pp is not None and round(pp, 4) != round(p, 4):
                    breaks.append(mk("price", src, "price", fmt_price(b_p) if b_p is not None else "",
                                     fmt_price(k_p) if k_p is not None else "", fmt_price(p), s * (pp - p) * q,
                                     exec_id=xid))

        # settlement date
        sd = settlement_date(con, sec["mic"], bo["trade_date"])
        for src, val in (("internal", bo["settlement_date"]), ("broker", conf["settlement_date"] if conf else None)):
            if val is not None and val != sd:
                breaks.append(mk("settlement_date", src, "settlement_date", bo["settlement_date"],
                                 conf["settlement_date"] if conf else "", sd, 0.0))

        # commission (only where the blotter's broker is right: else it's part of wrong_broker)
        right = commission(con, exec_broker, ccy, true_gross)
        tol = 1.0 * 10 ** -minor_unit(con, ccy)
        srcs = [("broker", conf["commission"] if conf else None)]
        if bo["broker"] == exec_broker:
            srcs.append(("internal", bo["commission"]))
        for src, val in srcs:
            if val is not None and abs(val - right) > tol + 1e-9:
                breaks.append(mk("commission", src, "commission", fmt_money(con, ccy, bo["commission"]),
                                 fmt_money(con, ccy, conf["commission"]) if conf else "", fmt_money(con, ccy, right),
                                 val - right))
    return breaks


def store(con, breaks):
    con.execute("DELETE FROM recon_breaks WHERE trade_date IN (SELECT DISTINCT trade_date FROM blotter_orders)")
    for b in breaks:
        con.execute("INSERT INTO recon_breaks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [b["trade_date"], b["order_id"], b["exec_id"], b["break_type"], b["wrong_side"], b["field"],
                     b["our_value"], b["broker_value"], b["correct_value"], b["currency"], b["cash_impact_local"],
                     b["compliance_relevant"], b["recipient"], b["counterparty"]])

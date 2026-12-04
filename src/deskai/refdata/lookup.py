"""Reference-data lookups used by the validator (Phase 1 step 3) and the CLI."""
import math


def security(con, ticker):
    """Securities-master row as a dict, or None if the ticker isn't in the master."""
    cur = con.execute("SELECT * FROM securities WHERE ticker = ?", [ticker.strip().upper()])
    row = cur.fetchone()
    return dict(zip([d[0] for d in cur.description], row)) if row else None


def tick_size(con, tick_table, price):
    for lower, upper, incl, tick in con.execute(
            "SELECT price_lower, price_upper, upper_inclusive, tick FROM tick_ladders WHERE tick_table = ? ORDER BY price_lower",
            [tick_table]).fetchall():
        above = price > lower if incl else price >= lower
        below = upper is None or (price <= upper if incl else price < upper)
        if above and below:
            return tick
    return None


def on_tick(price, tick):
    """True if price is a whole number of ticks (tolerant of float error)."""
    n = price / tick
    return math.isclose(n, round(n), abs_tol=1e-6)


def ref_price(con, ticker):
    row = con.execute("SELECT ref_price FROM ref_prices WHERE ticker = ? ORDER BY price_date DESC LIMIT 1",
                      [ticker.strip().upper()]).fetchone()
    return row[0] if row else None


def daily_band(con, ticker):
    """(low, high, rule) for a limit price, from the reference price and the security's limit rule.
    Returns None where no band applies (futures in Phase 1, or no reference price)."""
    sec = security(con, ticker)
    ref = ref_price(con, ticker)
    if not sec or ref is None or sec["price_limit_rule"] == "NONE":
        return None
    rows = con.execute("""SELECT base_from_incl, base_to_excl, limit_abs, limit_pct FROM price_limits
                          WHERE rule = ? ORDER BY base_from_incl""", [sec["price_limit_rule"]]).fetchall()
    for lo, hi, lim_abs, lim_pct in rows:
        if ref >= lo and (hi is None or ref < hi):
            if lim_abs is not None:
                return ref - lim_abs, ref + lim_abs, sec["price_limit_rule"]
            if lim_pct.startswith("config:"):
                key = lim_pct.split(":", 1)[1]
                lim_pct = con.execute("SELECT value FROM desk_config WHERE key = ?", [key]).fetchone()[0]
            pct = float(lim_pct) / 100
            return ref * (1 - pct), ref * (1 + pct), sec["price_limit_rule"]
    return None

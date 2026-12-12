"""Calendars, settlement dates, currencies and commission (DEFINITIONS.md s.3-5)."""
import datetime as dt
import decimal


class OutsideCoverage(ValueError):
    """The holiday calendar doesn't cover this date: refuse rather than guess."""


def _date(d):
    return d if isinstance(d, dt.date) and not isinstance(d, dt.datetime) else dt.date.fromisoformat(str(d)[:10])


def _covered(con, mic, d):
    row = con.execute("SELECT from_date, to_date FROM calendar_coverage WHERE exchange_mic = ?", [mic]).fetchone()
    if row is None or not (row[0] <= d <= row[1]):
        raise OutsideCoverage(f"{mic} calendar does not cover {d} (coverage: {row})")


def _closed(con, mic, d):
    row = con.execute("SELECT closed_for FROM market_holidays WHERE exchange_mic = ? AND date = ?", [mic, d]).fetchone()
    return row[0] if row else None


def is_trading_day(con, mic, d):
    d = _date(d)
    _covered(con, mic, d)
    return d.weekday() < 5 and _closed(con, mic, d) is None


def is_settlement_day(con, mic, d):
    """Weekday and not a full holiday. Settlement-only days (no trading) ARE settlement days."""
    d = _date(d)
    _covered(con, mic, d)
    return d.weekday() < 5 and _closed(con, mic, d) != "trading_and_settlement"


def settlement_date(con, mic, trade_date):
    """trade date + the market's cycle, counted in settlement days (DEFINITIONS.md s.4)."""
    n = con.execute("SELECT cycle_days FROM settlement_cycles WHERE exchange_mic = ?", [mic]).fetchone()[0]
    d = _date(trade_date)
    while n:
        d += dt.timedelta(days=1)
        if is_settlement_day(con, mic, d):
            n -= 1
    _covered(con, mic, d)
    return d


def minor_unit(con, currency):
    return con.execute("SELECT minor_unit FROM currencies WHERE currency = ?", [currency]).fetchone()[0]


def round_money(con, currency, x):
    """Round half-up (away from zero) to the currency's minor unit."""
    q = decimal.Decimal(1).scaleb(-minor_unit(con, currency))
    return float(decimal.Decimal(repr(x)).quantize(q, rounding=decimal.ROUND_HALF_UP))


def commission(con, broker, currency, gross):
    """max(rate_bps x gross / 1e4, minimum), rounded half-up to the minor unit (DEFINITIONS.md s.5)."""
    rate, minimum = con.execute("SELECT rate_bps, minimum FROM commission_schedule WHERE broker = ? AND currency = ?",
                                [broker, currency]).fetchone()
    return round_money(con, currency, max(rate * abs(gross) / 1e4, minimum))

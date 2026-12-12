"""Reconciliation reference data: sources, calendars, settlement dates, commission (DEFINITIONS.md s.3-5)."""
import datetime as dt

import pytest

from deskai.db.build import build
from deskai.recon.refdata import (OutsideCoverage, commission, is_settlement_day, is_trading_day, round_money,
                                  settlement_date)


@pytest.fixture(scope="module")
def con():
    return build(":memory:")


@pytest.mark.parametrize("table", ["market_holidays", "calendar_coverage", "settlement_cycles", "currencies", "regulatory_notes"])
def test_every_row_has_a_source_and_status(con, table):
    assert con.execute(f"SELECT count(*) FROM {table}").fetchone()[0] > 0
    assert con.execute(f"SELECT count(*) FROM {table} WHERE trim(source) = '' OR trim(status) = ''").fetchone()[0] == 0


def test_commission_schedule_is_labelled_fictional(con):
    assert con.execute("SELECT count(*) FROM commission_schedule WHERE note NOT LIKE 'FICTIONAL%SYNTHETIC%'").fetchone()[0] == 0
    assert con.execute("SELECT count(DISTINCT broker), count(DISTINCT currency) FROM commission_schedule").fetchone() == (5, 4)


def test_four_markets_t_plus_2(con):
    assert dict(con.execute("SELECT exchange_mic, cycle_days FROM settlement_cycles").fetchall()) == \
        {"XTKS": 2, "XHKG": 2, "XKRX": 2, "XTAI": 2}


@pytest.mark.parametrize("mic,trade,settle,why", [
    ("XTAI", "2027-02-01", "2027-02-03", "2-3 Feb: no trading but settlement days (TWSE)"),
    ("XTAI", "2027-01-29", "2027-02-02", "Friday trade settles on a settlement-only day"),
    ("XTAI", "2027-02-11", "2027-02-15", "first trading day after Lunar New Year"),
    ("XHKG", "2027-02-04", "2027-02-10", "8-9 Feb closed (HKEX CT/077/26)"),
    ("XHKG", "2027-02-05", "2027-02-11", "half trading day; 8-9 Feb closed"),
    ("XKRX", "2027-02-05", "2027-02-11", "8-9 Feb Seollal (unverified)"),
    ("XTKS", "2027-02-10", "2027-02-15", "11 Feb National Foundation Day"),
    ("XTKS", "2027-02-22", "2027-02-25", "23 Feb Emperor's Birthday"),
    ("XTKS", "2027-02-01", "2027-02-03", "ordinary week"),
])
def test_settlement_date(con, mic, trade, settle, why):
    assert settlement_date(con, mic, trade) == dt.date.fromisoformat(settle), why


def test_settlement_only_day_is_not_a_trading_day(con):
    assert not is_trading_day(con, "XTAI", "2027-02-02") and is_settlement_day(con, "XTAI", "2027-02-02")
    assert is_trading_day(con, "XHKG", "2027-02-05")          # half day still trades
    assert not is_trading_day(con, "XHKG", "2027-02-08") and not is_settlement_day(con, "XHKG", "2027-02-08")


def test_refuses_dates_outside_the_calendar(con):
    with pytest.raises(OutsideCoverage):
        settlement_date(con, "XKRX", "2027-03-15")              # Korea calendar covers Jan-Feb 2027 only
    with pytest.raises(OutsideCoverage):
        is_trading_day(con, "XHKG", "2028-01-03")


def test_commission_rate_minimum_and_rounding(con):
    assert commission(con, "Broker A", "HKD", 1_234_567.891) == 740.74     # 6 bps
    assert commission(con, "Broker D", "JPY", 100_000) == 2000.0           # minimum
    assert commission(con, "Broker B", "JPY", 25_000_000) == 20000.0       # 8 bps, whole yen
    assert round_money(con, "HKD", 2.345) == 2.35 and round_money(con, "JPY", 2.5) == 3.0

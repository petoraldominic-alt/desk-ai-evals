"""Synthetic market simulator: sessions, lunch breaks, closing auctions, volume, reproducibility."""
import datetime as dt

import pytest

from deskai.db.build import build
from deskai.marketsim.simulate import close_auction_time, expected_profile, simulate, simulate_day

DAY = dt.date(2027, 1, 4)
NAMES = {"XTKS": "7203 JT", "XHKG": "700 HK", "XKRX": "005930 KS", "XTAI": "2330 TT"}


@pytest.fixture(scope="module")
def con():
    c = build(":memory:")
    simulate(c, list(NAMES.values()), [DAY, DAY + dt.timedelta(days=1)])
    return c


def times(con, ticker, phase):
    return [r[0].time() for r in con.execute(
        "SELECT ts_local FROM market_bars WHERE ticker = ? AND trade_date = ? AND phase = ? ORDER BY ts_local",
        [ticker, DAY, phase]).fetchall()]


@pytest.mark.parametrize("mic,first,last,n", [
    ("XTKS", "09:00", "15:24", 150 + 175),     # 9:00-11:30, 12:30-15:25
    ("XHKG", "09:30", "15:59", 150 + 180),     # 9:30-12:00, 13:00-16:00
    ("XKRX", "09:00", "15:19", 380),           # 9:00-15:20, no lunch
    ("XTAI", "09:00", "13:24", 265),           # 9:00-13:25, no lunch
])
def test_continuous_minutes(con, mic, first, last, n):
    t = times(con, NAMES[mic], "CONTINUOUS")
    assert (t[0].strftime("%H:%M"), t[-1].strftime("%H:%M"), len(t)) == (first, last, n)


@pytest.mark.parametrize("mic,lunch", [("XTKS", ("11:30", "12:30")), ("XHKG", ("12:00", "13:00"))])
def test_no_trading_in_lunch_break(con, mic, lunch):
    lo, hi = (dt.datetime.strptime(x, "%H:%M").time() for x in lunch)
    assert not [t for t in times(con, NAMES[mic], "CONTINUOUS") if lo <= t < hi]


@pytest.mark.parametrize("mic", ["XKRX", "XTAI"])
def test_no_lunch_break(con, mic):
    t = times(con, NAMES[mic], "CONTINUOUS")
    gaps = [(b.hour * 60 + b.minute) - (a.hour * 60 + a.minute) for a, b in zip(t, t[1:])]
    assert set(gaps) == {1}


@pytest.mark.parametrize("mic,uncross", [("XTKS", "15:30"), ("XHKG", "16:10"), ("XKRX", "15:30"), ("XTAI", "13:30")])
def test_one_closing_auction_print_at_the_uncross(con, mic, uncross):
    t = times(con, NAMES[mic], "CLOSE_AUCTION")
    assert [x.strftime("%H:%M") for x in t] == [uncross]
    assert close_auction_time(con, mic).strftime("%H:%M") == uncross
    o, h, l, c, v = con.execute("""SELECT open, high, low, close, volume FROM market_bars
                                   WHERE ticker = ? AND trade_date = ? AND phase = 'CLOSE_AUCTION'""",
                                [NAMES[mic], DAY]).fetchone()
    assert o == h == l == c and v > 0


@pytest.mark.parametrize("mic", list(NAMES))
def test_expected_profile_is_u_shaped_and_sums_to_one(con, mic):
    prof = expected_profile(con, mic)
    shares = [s for _, s in prof]
    assert abs(sum(shares) - 1) < 1e-9
    mid = shares[len(shares) // 2]
    assert shares[0] > 2 * mid and shares[-1] > 2 * mid


def test_bars_are_consistent(con):
    bad = con.execute("""SELECT count(*) FROM market_bars WHERE NOT (low <= least(open, close, vwap)
                         AND high >= greatest(open, close, vwap) AND low > 0 AND volume >= 0)""").fetchone()[0]
    assert bad == 0


def test_volume_is_in_whole_lots(con):
    assert con.execute("""SELECT count(*) FROM market_bars b JOIN securities s USING (ticker)
                          WHERE b.volume % s.lot_size <> 0""").fetchone()[0] == 0


def test_all_bars_labelled_synthetic(con):
    assert con.execute("SELECT bool_and(synthetic) FROM market_bars").fetchone()[0]


def test_same_seed_same_bars_different_seed_different_bars():
    c = build(":memory:")
    a, _ = simulate_day(c, "700 HK", DAY, 375.0, seed=7)
    b, _ = simulate_day(c, "700 HK", DAY, 375.0, seed=7)
    d, _ = simulate_day(c, "700 HK", DAY, 375.0, seed=8)
    assert a == b and a != d


def test_day_two_starts_at_day_one_close(con):
    close1 = con.execute("""SELECT close FROM market_bars WHERE ticker = '700 HK' AND trade_date = ?
                            AND phase = 'CLOSE_AUCTION'""", [DAY]).fetchone()[0]
    open2 = con.execute("""SELECT open FROM market_bars WHERE ticker = '700 HK' AND trade_date = ?
                           ORDER BY ts_local LIMIT 1""", [DAY + dt.timedelta(days=1)]).fetchone()[0]
    assert open2 == pytest.approx(close1)


def test_average_daily_volume_matches_adv():
    c = build(":memory:")
    days = [DAY + dt.timedelta(days=i) for i in range(40)]
    simulate(c, ["2330 TT"], days)
    ratio = c.execute("""SELECT avg(v) / (SELECT adv_shares FROM sim_params WHERE ticker = '2330 TT') FROM
                         (SELECT sum(volume) v FROM market_bars WHERE ticker = '2330 TT' GROUP BY trade_date)""").fetchone()[0]
    assert 0.85 < ratio < 1.15


def test_unsupported_market_is_refused():
    with pytest.raises(ValueError, match="Phase 2 covers"):
        simulate_day(build(":memory:"), "BHP AU", DAY, 45.2)

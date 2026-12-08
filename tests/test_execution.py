"""Execution simulator: caps, lots, sessions, limits, algos, broker impact."""
import datetime as dt

import pytest

from deskai.db.build import build
from deskai.execution.engine import execute
from deskai.marketsim.simulate import simulate
from deskai.tca.engine import order_tca

D = dt.date(2027, 1, 4)


@pytest.fixture(scope="module")
def con():
    c = build(":memory:")
    simulate(c, ["6758 JT", "700 HK", "005930 KS", "2330 TT"], [D])
    return c


def run(con, **o):
    o.setdefault("order_id", "t-" + "-".join(f"{k}{v}" for k, v in sorted(o.items())))
    o.setdefault("broker", "Broker C")
    return execute(con, o, D)


def bar_volume(con, ticker, ts):
    return con.execute("SELECT volume FROM market_bars WHERE ticker = ? AND ts_local = ?", [ticker, ts]).fetchone()[0]


@pytest.mark.parametrize("algo", ["VWAP", "TWAP", "POV"])
def test_participation_cap_never_exceeded(con, algo):
    _, fills = run(con, ticker="6758 JT", side="BUY", quantity=1_000_000, algo=algo, max_participation_pct=5)
    assert fills and all(f["quantity"] <= 0.05 * bar_volume(con, "6758 JT", f["ts_local"]) + 1e-9 for f in fills)


def test_fills_are_whole_lots(con):
    _, fills = run(con, ticker="2330 TT", side="SELL", quantity=150_000, algo="TWAP")
    assert all(f["quantity"] % 1000 == 0 for f in fills)


@pytest.mark.parametrize("ticker,lunch", [("6758 JT", ("11:30", "12:30")), ("700 HK", ("12:00", "13:00"))])
def test_no_fills_in_lunch_break(con, ticker, lunch):
    lo, hi = (dt.datetime.strptime(x, "%H:%M").time() for x in lunch)
    _, fills = run(con, ticker=ticker, side="BUY", quantity=200_000, algo="TWAP")
    assert fills and not [f for f in fills if lo <= f["ts_local"].time() < hi]


def test_close_algo_trades_only_in_the_auction(con):
    _, fills = run(con, ticker="005930 KS", side="BUY", quantity=75_000, algo="CLOSE")
    assert [f["phase"] for f in fills] == ["CLOSE_AUCTION"] and fills[0]["ts_local"].time() == dt.time(15, 30)


def test_twap_skips_the_auction_vwap_uses_it(con):
    _, twap = run(con, ticker="700 HK", side="BUY", quantity=200_000, algo="TWAP")
    _, vwap = run(con, ticker="700 HK", side="BUY", quantity=200_000, algo="VWAP")
    assert "CLOSE_AUCTION" not in {f["phase"] for f in twap}
    assert "CLOSE_AUCTION" in {f["phase"] for f in vwap}


@pytest.mark.parametrize("algo", ["VWAP", "TWAP"])
def test_uncapped_schedule_completes(con, algo):
    row, _ = run(con, ticker="6758 JT", side="SELL", quantity=300_000, algo=algo)
    assert row["filled_quantity"] == 300_000


@pytest.mark.parametrize("side,ok", [("BUY", lambda p, lim: p <= lim), ("SELL", lambda p, lim: p >= lim)])
def test_limit_price_respected(con, side, ok):
    lim = 375.0
    _, fills = run(con, ticker="700 HK", side=side, quantity=200_000, algo="VWAP", limit_price=lim)
    assert all(ok(f["price"], lim) for f in fills)


def test_window_respected(con):
    _, fills = run(con, ticker="700 HK", side="BUY", quantity=100_000, algo="TWAP", start_time="10:00", end_time="11:00")
    assert all(dt.time(10) <= f["ts_local"].time() < dt.time(11) for f in fills)


@pytest.mark.parametrize("side,sign", [("BUY", 1), ("SELL", -1)])
def test_impact_and_spread_are_costs_for_both_sides(con, side, sign):
    row, fills = run(con, ticker="6758 JT", side=side, quantity=500_000, algo="VWAP", broker="Broker A")
    q = sum(f["quantity"] for f in fills)
    avg_vs_bar = sum(f["quantity"] * (f["price"] / f["bar_vwap"] - 1) for f in fills) / q
    assert sign * avg_vs_bar > 0
    assert order_tca(con, row["order_id"])["vs_vwap_bps"] > 0


def test_higher_impact_broker_costs_more(con):
    a, _ = run(con, ticker="6758 JT", side="BUY", quantity=800_000, algo="VWAP", broker="Broker A", order_id="bA")
    d, _ = run(con, ticker="6758 JT", side="BUY", quantity=800_000, algo="VWAP", broker="Broker D", order_id="bD")
    assert order_tca(con, "bD")["vs_vwap_bps"] > order_tca(con, "bA")["vs_vwap_bps"]


def test_same_seed_same_fills(con):
    _, f1 = run(con, ticker="700 HK", side="BUY", quantity=200_000, algo="POV", order_id="rep")
    _, f2 = run(con, ticker="700 HK", side="BUY", quantity=200_000, algo="POV", order_id="rep")
    assert f1 == f2


@pytest.mark.parametrize("bad,match", [
    (dict(quantity=150), "whole number of 100-share lots"),
    (dict(broker="Goldman"), "unknown broker"),
    (dict(algo="ICEBERG"), "algo must be one of"),
    (dict(side="HOLD"), "unknown side"),
])
def test_bad_orders_refused(con, bad, match):
    o = dict(order_id="bad", ticker="6758 JT", side="BUY", quantity=1000, algo="VWAP", broker="Broker A")
    o.update(bad)
    with pytest.raises(ValueError, match=match):
        execute(con, o, D)

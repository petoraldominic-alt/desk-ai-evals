"""TCA engine against hand-computed answers. Positive bps = a cost to us, for buys and sells."""
import datetime as dt

import pytest

from deskai.db.build import build
from deskai.tca.engine import compare, order_tca, pairwise, ranking

D = dt.date(2030, 1, 2)          # a date the simulator never uses


def ts(hm):
    return dt.datetime.combine(D, dt.datetime.strptime(hm, "%H:%M").time())


def market(con, close=103.0):
    """Hand-made bars for 700 HK: two minutes at VWAP 100 and 102 (volume 1,000 each), then the close."""
    con.executemany("INSERT INTO market_bars VALUES ('700 HK', ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, true)", [
        [D, ts("09:30"), "CONTINUOUS", 100, 100, 100, 100, 100, 1000],
        [D, ts("09:31"), "CONTINUOUS", 102, 102, 102, 102, 102, 1000],
        [D, ts("16:10"), "CLOSE_AUCTION", close, close, close, close, close, 1000],
    ])


def order(con, oid, side, qty, fills, arrival=100.0, end="09:31"):
    con.execute("""INSERT INTO orders VALUES (?, ?, '700 HK', ?, ?, 'VWAP', 'Broker A', NULL, NULL, ?, ?, ?, ?, 0)""",
                [oid, D, side, qty, ts("09:30"), ts(end), arrival, sum(q for _, q, _ in fills)])
    if fills:
        con.executemany("INSERT INTO fills VALUES (?, ?, 'CONTINUOUS', ?, ?, 0, 0, 0, 0)",
                        [[oid, ts(t), q, p] for t, q, p in fills])
    return order_tca(con, oid)


@pytest.fixture
def con():
    c = build(":memory:")
    market(c)
    return c


# --- implementation shortfall sign: buys and sells, costs and gains ---

@pytest.mark.parametrize("side,price,expected", [
    ("BUY", 101, 100.0),            # paid 1% above arrival: a cost
    ("BUY", 99, -100.0),            # paid 1% below arrival: a gain
    ("SELL", 101, -100.0),          # sold 1% above arrival: a gain
    ("SELL", 99, 100.0),            # sold 1% below arrival: a cost
    ("SELL_SHORT", 99, 100.0),      # a short sale is a sell
    ("BUY_TO_COVER", 101, 100.0),   # a cover is a buy
])
def test_shortfall_sign_fully_filled(con, side, price, expected):
    r = order(con, "o", side, 1000, [("09:30", 1000, price)])
    assert r["is_bps"] == pytest.approx(expected)
    assert r["is_opportunity_bps"] == 0


@pytest.mark.parametrize("side,expected_vwap,expected_close", [
    ("BUY", 100 * (101 - 101) / 101, (101 - 103) / 103 * 1e4),     # interval VWAP 101: flat; 2 below the close: a gain
    ("SELL", 0.0, -(101 - 103) / 103 * 1e4),                        # sold 2 below the close: a cost
])
def test_vwap_and_close_sign(con, side, expected_vwap, expected_close):
    r = order(con, "o", side, 1000, [("09:30", 500, 100), ("09:31", 500, 102)])
    assert r["interval_vwap"] == pytest.approx(101)
    assert r["vs_vwap_bps"] == pytest.approx(expected_vwap)
    assert r["vs_close_bps"] == pytest.approx(expected_close)


def test_vwap_slippage_buy_vs_sell_same_fills_opposite_sign(con):
    b = order(con, "b", "BUY", 1000, [("09:30", 1000, 101.5)])
    s = order(con, "s", "SELL", 1000, [("09:30", 1000, 101.5)])
    assert b["vs_vwap_bps"] > 0 > s["vs_vwap_bps"] and b["vs_vwap_bps"] == pytest.approx(-s["vs_vwap_bps"])


# --- the cost of unfilled shares ---

def test_partial_buy_counts_unfilled_shares_at_the_close(con):
    # 600 of 1,000 filled at 101; arrival 100; close 103.
    r = order(con, "o", "BUY", 1000, [("09:30", 600, 101)])
    assert r["fill_rate"] == pytest.approx(0.6)
    assert r["is_execution_bps"] == pytest.approx(100 * 0.6)      # 1% on 60% of the order
    assert r["is_opportunity_bps"] == pytest.approx(300 * 0.4)    # price ran 3% on the 40% not bought
    assert r["is_bps"] == pytest.approx(180)


def test_partial_sell_unfilled_shares_when_price_rose_is_a_gain(con):
    r = order(con, "o", "SELL", 1000, [("09:30", 600, 101)])
    assert r["is_execution_bps"] == pytest.approx(-60)
    assert r["is_opportunity_bps"] == pytest.approx(-120)         # the unsold 40% is worth more now
    assert r["is_bps"] == pytest.approx(-180)


def test_unfilled_buy_when_price_fell_is_a_gain():
    c = build(":memory:")
    market(c, close=97.0)
    r = order(c, "o", "BUY", 1000, [("09:30", 500, 100)])
    assert r["is_opportunity_bps"] == pytest.approx(-300 * 0.5)


def test_nothing_filled(con):
    r = order(con, "o", "BUY", 1000, [])
    assert r["fill_rate"] == 0 and r["avg_price"] is None and r["vs_vwap_bps"] is None
    assert r["is_bps"] == pytest.approx(300)                     # all opportunity cost


def test_participation(con):
    r = order(con, "o", "BUY", 1000, [("09:30", 100, 100), ("09:31", 100, 102)])
    assert r["participation"] == pytest.approx(200 / 2000)


# --- rankings ---

def rows(group, values, notional=1.0):
    return [dict(broker=group, is_bps=v, notional=notional) for v in values]


def test_ranking_is_notional_weighted_and_best_first():
    rs = [dict(broker="X", is_bps=10, notional=3), dict(broker="X", is_bps=20, notional=1)] + rows("Y", [5, 5, 5])
    r = ranking(rs, min_orders=2)
    assert [g["group"] for g in r] == ["Y", "X"]
    assert r[1]["mean_bps"] == pytest.approx(12.5)               # (10*3 + 20*1) / 4


def test_clear_difference_is_significant():
    a = ranking(rows("A", [1, 2, 3, 2, 1, 2]) + rows("D", [20, 21, 19, 22, 20, 21]))
    assert compare(a[0], a[1])["significant"]


def test_noisy_difference_is_not_significant():
    a = ranking(rows("A", [5, -20, 30, 0, 12, -8]) + rows("E", [10, 40, -25, 15, 2, 20]))
    assert not compare(a[0], a[1])["significant"]


def test_small_groups_are_flagged_and_never_significant():
    r = ranking(rows("A", [1, 1.1, 0.9]) + rows("D", [50, 51, 49]))
    assert not r[0]["enough_data"] and not compare(r[0], r[1])["significant"]


# --- pairwise comparisons (added after TCA Run 3) ---

def test_pairwise_covers_every_pair_better_first_with_positive_gap():
    r = ranking(rows("A", [1, 2, 3, 2, 1, 2]) + rows("B", [5, 6, 5, 6, 5, 6]) + rows("C", [20, 21, 19, 22, 20, 21]))
    p = pairwise(r)
    assert [(x["better"], x["worse"]) for x in p] == [("A", "B"), ("A", "C"), ("B", "C")]
    assert all(x["diff_bps"] > 0 and x["ci_low"] <= x["diff_bps"] <= x["ci_high"] for x in p)
    bc = p[2]
    assert bc["diff_bps"] == pytest.approx(r[2]["mean_bps"] - r[1]["mean_bps"])
    assert bc["significant"] == compare(r[2], r[1])["significant"] is True


def test_pairwise_matches_vs_best_and_respects_small_groups():
    r = ranking(rows("A", [1, 1.1, 0.9]) + rows("B", [5, 6, 5, 6, 5, 6]) + rows("C", [20, 21, 19, 22, 20, 21]))
    p = {(x["better"], x["worse"]): x for x in pairwise(r)}
    assert not p[("A", "B")]["significant"] and not p[("A", "C")]["significant"]   # A has 3 orders
    assert p[("B", "C")]["significant"]                                          # both rankable

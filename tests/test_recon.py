"""Reconciliation: books, matcher, planted breaks and traps (evals/recon/DEFINITIONS.md)."""
import datetime as dt
import random

import pytest

from deskai.db.build import build
from deskai.execution.engine import execute
from deskai.marketsim.simulate import simulate
from deskai.recon import plant
from deskai.recon.books import build_books
from deskai.recon.matcher import find_breaks

DATE = dt.date(2027, 2, 4)            # Thu: HK settles 10 Feb (8-9 Feb closed), Japan 8 Feb, Korea 10 Feb
TICKERS = ["700 HK", "7203 JT", "005930 KS", "1299 HK"]
KEYS = ("order_id", "exec_id", "break_type", "wrong_side", "our_value", "broker_value", "correct_value",
        "cash_impact_local", "compliance_relevant", "recipient", "counterparty", "correction")


def day(seed=11):
    con = build(":memory:")
    simulate(con, TICKERS, [DATE], seed=seed)
    sides = ["BUY", "SELL", "SELL_SHORT", "BUY_TO_COVER", "SELL", "BUY", "SELL_SHORT", "BUY"]
    for i, side in enumerate(sides):
        t = TICKERS[i % len(TICKERS)]
        lot = con.execute("SELECT lot_size FROM securities WHERE ticker = ?", [t]).fetchone()[0]
        adv = con.execute("SELECT adv_shares FROM sim_params WHERE ticker = ?", [t]).fetchone()[0]
        execute(con, dict(order_id=f"T-{i + 1:02d}", ticker=t, side=side, quantity=max(lot, int(adv * 0.01 // lot) * lot),
                          algo="VWAP", broker=plant.BROKERS[i % 5], max_participation_pct=None), DATE, seed=seed)
    return con, build_books(con, DATE)


def key(b):
    return (b["order_id"], b["exec_id"], b["break_type"], b["wrong_side"])


def test_clean_day_has_no_breaks():
    con, ids = day()
    assert len(ids) == 8 and find_breaks(con, DATE) == []


def test_clean_books_agree_everywhere():
    con, _ = day()
    assert con.execute("SELECT count(*) FROM executions").fetchone()[0] == con.execute("SELECT count(*) FROM blotter_execs").fetchone()[0] \
        == con.execute("SELECT count(*) FROM broker_lines").fetchone()[0]
    # buy-to-cover is booked as such internally but reported as BUY by the broker and the executions
    assert con.execute("SELECT side FROM blotter_orders WHERE order_id = 'T-04'").fetchone()[0] == "BUY_TO_COVER"
    assert con.execute("SELECT side FROM broker_confirms WHERE order_id = 'T-04'").fetchone()[0] == "BUY"
    sd = dict(con.execute("SELECT ticker, settlement_date FROM blotter_orders").fetchall())
    assert sd["700 HK"] == dt.date(2027, 2, 10) and sd["7203 JT"] == dt.date(2027, 2, 8)


@pytest.mark.parametrize("trap", sorted(plant.TRAPS))
def test_traps_are_never_breaks(trap):
    con, ids = day()
    rng = random.Random(3)
    assert any(plant.TRAPS[trap](con, rng, oid) for oid in ids)
    assert find_breaks(con, DATE) == []


CASES = [(t, s) for t in plant.PLANTERS for s in ("broker", "internal")
         if not (t in plant.BROKER_ONLY and s == "internal") and not (t in plant.INTERNAL_ONLY and s == "broker")]


@pytest.mark.parametrize("break_type,side", CASES)
def test_each_planted_break_is_found_exactly(break_type, side):
    con, ids = day()
    rng = random.Random(5)
    oid = next(o for o in ids if break_type != "short_marking" or plant.Order(con, o).side in ("SELL", "SELL_SHORT"))
    exp = plant.PLANTERS[break_type](con, rng, oid, side)
    found = find_breaks(con, DATE)
    assert [key(b) for b in found] == [key(exp)]
    assert {k: found[0][k] for k in KEYS} == {k: exp[k] for k in KEYS}


def test_planted_breaks_survive_traps_on_the_same_order():
    con, ids = day()
    rng = random.Random(9)
    oid = ids[0]
    plant.trap_split_lines(con, rng, oid)
    plant.trap_twin_executions(con, rng, oid)
    exp = plant.plant_price(con, rng, oid, "broker")
    assert [key(b) for b in find_breaks(con, DATE)] == [key(exp)]


def test_swap_gives_two_internal_wrong_broker_breaks():
    con, ids = day()
    exp = plant.plant_swap(con, random.Random(1), ids[0], ids[1])
    found = find_breaks(con, DATE)
    assert sorted(map(key, found)) == sorted(map(key, exp))
    assert all(b["recipient"] == "internal_operations" and b["counterparty"] is None for b in found)


# --- hand-computed signs and amounts on a tiny book (DEFINITIONS.md s.7) ---

def tiny(side):
    """One HK order: executions 1,000 @ 100.0 and 500 @ 101.0 via Broker A (6 bps, min HKD 100)."""
    con = build(":memory:")
    d = DATE
    con.execute("INSERT INTO executions VALUES ('O1-X01','O1','Broker A',?,1000,100.0,'2027-02-04 10:00:00')", [side])
    con.execute("INSERT INTO executions VALUES ('O1-X02','O1','Broker A',?,500,101.0,'2027-02-04 11:00:00')", [side])
    # avg = (100000 + 50500) / 1500 = 100.3333; gross = 1500 x 100.3333 = 150499.95; commission 6 bps = 90.30 -> min 100
    con.execute("INSERT INTO blotter_orders VALUES ('O1','700 HK',?, 'Broker A', ?, '2027-02-10', 'HKD', 100.0)", [side, d])
    con.executemany("INSERT INTO blotter_execs VALUES ('O1', ?, ?, ?)", [["O1-X01", 1000, 100.0], ["O1-X02", 500, 101.0]])
    con.executemany("INSERT INTO broker_lines VALUES ('Broker A','O1',?,1,?,?,'2027-02-04 02:00:00')",
                    [["O1-X01", 1000, 100.0], ["O1-X02", 500, 101.0]])
    con.execute("""INSERT INTO broker_confirms VALUES ('Broker A','O1','700 HK',?,1500,100.3333,150499.95,100.0,?,
                   '2027-02-10','HKD',NULL)""", [side, d])
    return con


def only(con):
    b = find_breaks(con, DATE)
    assert len(b) == 1, b
    return b[0]


@pytest.mark.parametrize("side,sign", [("BUY", 1), ("SELL", -1)])
def test_missing_fill_sign(side, sign):
    con = tiny(side)
    con.execute("DELETE FROM broker_lines WHERE exec_id = 'O1-X02'")
    b = only(con)
    # buy: broker misses 500 @ 101 -> we'd pay 50,500 less (negative); sell: we'd receive less (positive)
    assert b["break_type"] == "missing_fill" and b["cash_impact_local"] == -sign * 50500.0
    assert (b["our_value"], b["broker_value"], b["correct_value"]) == ("1", "0", "1")
    assert b["recipient"] == "broker_sales_trader" and b["counterparty"] == "Broker A"


@pytest.mark.parametrize("side,sign", [("BUY", 1), ("SELL", -1)])
def test_price_break_sign_and_amount(side, sign):
    con = tiny(side)
    con.execute("UPDATE broker_lines SET price = 100.2 WHERE exec_id = 'O1-X01'")
    b = only(con)
    assert b["cash_impact_local"] == pytest.approx(sign * 200.0)      # 0.2 x 1,000
    assert (b["broker_value"], b["correct_value"], b["wrong_side"]) == ("100.2", "100", "broker")


def test_side_flip_amount_is_twice_gross():
    con = tiny("BUY")
    con.execute("UPDATE blotter_orders SET side = 'SELL'")
    b = only(con)
    assert b["break_type"] == "side" and b["wrong_side"] == "internal" and b["cash_impact_local"] == -2 * 150499.95
    assert b["recipient"] == "internal_operations" and b["counterparty"] is None


def test_short_marking_is_compliance_relevant_with_zero_cash():
    con = tiny("SELL_SHORT")
    con.execute("UPDATE broker_confirms SET side = 'SELL'")
    b = only(con)
    assert b["break_type"] == "short_marking" and b["compliance_relevant"] and b["cash_impact_local"] == 0.0
    assert b["recipient"] == "broker_sales_trader"


def test_commission_minimum_and_tolerance():
    con = tiny("BUY")
    con.execute("UPDATE broker_confirms SET commission = 100.01")      # within 1 minor unit: no break
    assert find_breaks(con, DATE) == []
    con.execute("UPDATE broker_confirms SET commission = 90.30")       # rate applied without the minimum
    b = only(con)
    assert (b["break_type"], b["broker_value"], b["correct_value"], b["cash_impact_local"]) == ("commission", "90.30", "100.00", -9.7)
    assert b["recipient"] == "broker_middle_office"


def test_settlement_date_break_routes_to_middle_office():
    con = tiny("BUY")
    con.execute("UPDATE broker_confirms SET settlement_date = '2027-02-08'")   # naive T+2, ignores the HK holiday
    b = only(con)
    assert (b["break_type"], b["broker_value"], b["correct_value"], b["recipient"]) == \
        ("settlement_date", "2027-02-08", "2027-02-10", "broker_middle_office")


def test_split_lines_and_twins_are_not_duplicates():
    con = tiny("BUY")
    con.execute("UPDATE broker_lines SET quantity = 400 WHERE exec_id = 'O1-X01'")
    con.execute("INSERT INTO broker_lines VALUES ('Broker A','O1','O1-X01',2,600,100.0,'2027-02-04 02:00:00')")
    assert find_breaks(con, DATE) == []
    con.execute("INSERT INTO broker_lines VALUES ('Broker A','O1','O1-X01',2,600,100.0,'2027-02-04 02:00:00')")
    b = only(con)                                                        # same exec_id AND line_no twice
    assert b["break_type"] == "duplicate_fill" and b["exec_id"] == "O1-X01" and b["broker_value"] == "2"

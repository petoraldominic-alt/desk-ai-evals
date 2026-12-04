"""Securities master: integrity, exchange rules, and consistency with the eval datasets."""
import glob
import os

import pytest
import yaml

from deskai.db.build import build
from deskai.refdata.lookup import daily_band, on_tick, ref_price, security, tick_size

REPO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DATASETS = sorted(glob.glob(os.path.join(REPO, "evals", "intake", "datasets", "*.yaml")))


@pytest.fixture(scope="module")
def con():
    return build(":memory:")


def gold_orders():
    for path in DATASETS:
        for case in yaml.safe_load(open(path)):
            v = case["vars"]
            for ticket in [v["expected"]] + v.get("also_accept", []):
                for o in ticket.get("orders") or []:
                    if o.get("instrument"):
                        yield os.path.basename(path), case.get("description", ""), o


def test_about_fifty_names_all_markets(con):
    n = dict(con.execute("SELECT exchange_mic, count(*) FROM securities GROUP BY 1").fetchall())
    assert 45 <= sum(n.values()) <= 60
    assert {"XTKS", "XHKG", "XKRX", "XTAI", "XASX"} <= set(n)


def test_every_value_has_a_source(con):
    blank = con.execute("""SELECT ticker FROM securities WHERE trim(lot_size_source) = ''
                           OR trim(tick_table_source) = '' OR trim(price_limit_source) = ''""").fetchall()
    assert not blank


def test_reference_prices_are_labelled_synthetic(con):
    assert con.execute("SELECT bool_and(synthetic) FROM ref_prices").fetchone()[0]


def test_reference_prices_on_tick_grid(con):
    for ticker, table, px in con.execute(
            "SELECT s.ticker, s.tick_table, r.ref_price FROM securities s JOIN ref_prices r USING (ticker)").fetchall():
        tick = tick_size(con, table, px)
        assert tick is not None and on_tick(px, tick), (ticker, px, tick)


@pytest.mark.parametrize("ticker,lot", [("700 HK", 100), ("1211 HK", 100), ("2318 HK", 500), ("1398 HK", 1000),
                                        ("5 HK", 400), ("7203 JT", 100), ("6594 JT", 100), ("2330 TT", 1000)])
def test_lot_sizes(con, ticker, lot):
    assert security(con, ticker)["lot_size"] == lot


@pytest.mark.parametrize("table,price,tick", [
    ("HK_PART_A", 10.00, 0.005), ("HK_PART_A", 10.02, 0.01), ("HK_PART_A", 380, 0.2), ("HK_PART_A", 95.5, 0.05),
    ("JP_TOPIX500", 1000, 0.1), ("JP_TOPIX500", 1000.5, 0.5), ("JP_TOPIX500", 5420, 1),
    ("JP_OTHER", 3000, 1), ("JP_OTHER", 3005, 5),
    ("KR_KRX", 1999, 1), ("KR_KRX", 2000, 5), ("KR_KRX", 71500, 100),
    ("TW_TWSE", 9.99, 0.01), ("TW_TWSE", 10, 0.05), ("TW_TWSE", 160, 0.5),
    ("AU_ASX", 0.10, 0.001), ("AU_ASX", 45.2, 0.01),
])
def test_tick_band_boundaries(con, table, price, tick):
    assert tick_size(con, table, price) == tick


def test_tse_daily_limit_is_absolute_yen(con):
    lo, hi, rule = daily_band(con, "4063 JT")      # synthetic ref 5,420: base 5,000-7,000 -> +/- 1,000 yen
    assert rule == "JP_TSE" and (lo, hi) == (4420, 6420)


def test_desk_band_is_configurable():
    lo, hi, rule = daily_band(build(":memory:", band_pct=5), "700 HK")
    assert rule == "DESK_BAND" and (round(lo, 4), round(hi, 4)) == (356.25, 393.75)


def test_futures_have_no_band(con):
    assert daily_band(con, "NKH7") is None and daily_band(con, "HSIZ6") is None


def test_unknown_ticker(con):
    assert security(con, "9999 JT") is None


# --- consistency with the eval datasets: the stricter validator must not break a correct answer ---

def test_every_gold_instrument_is_in_the_master(con):
    missing = {o["instrument"] for _, _, o in gold_orders() if security(con, o["instrument"]) is None}
    assert not missing


def test_gold_share_quantities_are_whole_lots(con):
    bad = []
    for f, desc, o in gold_orders():
        if o.get("quantity_unit") in (None, "SHARES") and o.get("quantity") and security(con, o["instrument"])["asset_class"] == "EQUITY":
            if o["quantity"] % security(con, o["instrument"])["lot_size"]:
                bad.append((f, desc, o["instrument"], o["quantity"]))
    assert not bad


def test_gold_limit_prices_on_tick_and_inside_band(con):
    bad = []
    for f, desc, o in gold_orders():
        px = o.get("limit_price")
        if px is None:
            continue
        sec = security(con, o["instrument"])
        tick = tick_size(con, sec["tick_table"], px)
        band = daily_band(con, o["instrument"])
        if not (tick and on_tick(px, tick)) or (band and not band[0] <= px <= band[1]):
            bad.append((f, desc, o["instrument"], px, ref_price(con, o["instrument"]), band))
    assert not bad

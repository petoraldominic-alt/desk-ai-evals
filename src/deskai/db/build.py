"""Build the shared DuckDB database from the reference-data CSVs.

    python -m deskai.db.build                     # writes data/deskai.duckdb
    python -m deskai.db.build --db path.duckdb --band-pct 10

The database file is built, not committed: the CSVs in deskai/refdata are the source.
"""
import argparse
import os

import duckdb

PACKAGE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REFDATA = os.path.join(PACKAGE_DIR, "refdata")
SCHEMA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")
REPO = os.path.dirname(os.path.dirname(PACKAGE_DIR))
DEFAULT_DB = os.path.join(REPO, "data", "deskai.duckdb")
DEFAULT_BAND_PCT = 10.0


def build(db_path=DEFAULT_DB, band_pct=DEFAULT_BAND_PCT):
    """(Re)create the database at db_path (":memory:" allowed) and return a connection."""
    if db_path != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        for p in (db_path, db_path + ".wal"):
            if os.path.exists(p):
                os.remove(p)
    con = duckdb.connect(db_path)
    con.execute(open(SCHEMA).read())
    for table in ("securities", "tick_ladders", "price_limits", "ref_prices", "sessions"):
        path = os.path.join(REFDATA, f"{table}.csv")
        con.execute(f"INSERT INTO {table} SELECT * FROM read_csv(?, header=true, all_varchar=true)", [path])
    sim = os.path.join(PACKAGE_DIR, "marketsim")
    for table, fname in (("sim_params", "params.csv"), ("sim_assumptions", "assumptions.csv")):
        con.execute(f"INSERT INTO {table} SELECT * FROM read_csv(?, header=true, all_varchar=true)",
                    [os.path.join(sim, fname)])
    con.execute("INSERT INTO brokers SELECT * FROM read_csv(?, header=true, all_varchar=true)",
                [os.path.join(PACKAGE_DIR, "execution", "brokers.csv")])
    for table in ("market_holidays", "calendar_coverage", "settlement_cycles", "currencies", "regulatory_notes"):
        con.execute(f"INSERT INTO {table} SELECT * FROM read_csv(?, header=true, all_varchar=true)",
                    [os.path.join(REFDATA, f"{table}.csv")])
    con.execute("INSERT INTO commission_schedule SELECT * FROM read_csv(?, header=true, all_varchar=true)",
                [os.path.join(PACKAGE_DIR, "recon", "commission_schedule.csv")])
    con.executemany("INSERT INTO desk_config VALUES (?, ?, ?)", [
        ["recon_price_dp", "4", "Reconciliation: prices compared after rounding to this many decimals (DEFINITIONS.md s.3)"],
        ["recon_commission_tolerance_minor_units", "1",
         "Reconciliation: commission break only if the difference exceeds this many minor currency units"]])
    con.execute("INSERT INTO desk_config VALUES (?, ?, ?)",
                ["fat_finger_band_pct", str(float(band_pct)),
                 "Desk policy: max % a limit price may be from the reference price where the exchange sets no daily limit (HK, AU, US)"])
    _check(con)
    return con


def _check(con):
    """Integrity checks the schema can't express."""
    missing = con.execute("""SELECT ticker FROM securities s WHERE NOT EXISTS
        (SELECT 1 FROM tick_ladders t WHERE t.tick_table = s.tick_table)
        OR NOT EXISTS (SELECT 1 FROM price_limits p WHERE p.rule = s.price_limit_rule)""").fetchall()
    assert not missing, f"securities with no tick table or limit rule: {missing}"
    no_price = con.execute("SELECT ticker FROM securities EXCEPT SELECT ticker FROM ref_prices").fetchall()
    assert not no_price, f"securities with no reference price: {no_price}"
    not_labelled = con.execute("SELECT count(*) FROM ref_prices WHERE NOT synthetic OR source NOT LIKE 'SYNTHETIC%'").fetchone()[0]
    assert not_labelled == 0, "every Phase 1 reference price must be labelled synthetic"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--band-pct", type=float, default=DEFAULT_BAND_PCT)
    a = ap.parse_args()
    con = build(a.db, a.band_pct)
    for (t,) in con.execute("SELECT table_name FROM duckdb_tables() ORDER BY 1").fetchall():
        print(f"{t:14s} {con.execute(f'SELECT count(*) FROM {t}').fetchone()[0]:4d} rows")
    st = con.execute("""SELECT lot_size_status, count(*) FROM securities GROUP BY 1 ORDER BY 1""").fetchall()
    print("lot sizes:", dict(st), "| reference prices: all SYNTHETIC")
    print("wrote", a.db)


if __name__ == "__main__":
    main()

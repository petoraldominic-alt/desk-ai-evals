"""deskai command line.

    deskai intake "Buy 200k 700 HK limit 380"                 # model parses it, validator checks it (1 API call)
    deskai intake "Buy 200k 700 HK limit 380" --ticket t.json  # check a ticket you supply: no API call
    echo '{...}' | deskai intake "..." --ticket -              # ticket from stdin
    deskai intake "..." --json                                 # machine-readable output

    deskai execute "Buy 200k 700 HK VWAP" --ticket t.json --broker "Broker B" --date 2027-01-04
        # validate the ticket, then fill it against SYNTHETIC bars (no API call)
    deskai tca --by broker                                     # costs per order and broker ranking
    deskai recon --date 2027-01-04                             # blotter + broker files vs. executions: breaks (code)

Exit codes: 0 = the order would be sent, 2 = the ticket needs clarification
(nothing sent), 1 = error.
"""
import argparse
import json
import os
import sys

from deskai.intake.validator import validate


def _refdata(db_path, band_pct):
    """The securities master: a built database file if given, else in memory from the CSVs."""
    from deskai.db.build import build
    if db_path:
        import duckdb
        con = duckdb.connect(db_path, read_only=True)
        if band_pct is not None:
            raise SystemExit("--band-pct can't change a built database; rebuild it with "
                             "python -m deskai.db.build --band-pct N, or drop --db")
        return con
    return build(":memory:", band_pct=10.0 if band_pct is None else band_pct)


def _model_ticket(instruction, model):
    from deskai.intake.llm import MODELS, as_promptfoo_sends, call_model, load_schema, parse_ticket, render_prompt
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("ANTHROPIC_API_KEY is not set. Use --ticket to check a ticket offline.")
    prompt = as_promptfoo_sends(render_prompt(instruction))
    resp = call_model(prompt, MODELS.get(model, model), 1000, load_schema())
    ticket, text, _ = parse_ticket(resp)
    if ticket is None:
        raise SystemExit(f"model reply was not valid JSON: {text[:200]!r}")
    return ticket


def _read_ticket(arg):
    raw = sys.stdin.read() if arg == "-" else open(arg).read()
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise SystemExit(f"--ticket is not valid JSON: {e}")


def _print_human(instruction, source, raw, final, problems):
    print(f"Instruction: {instruction}")
    print(f"Ticket ({source}):")
    print(json.dumps(raw, indent=2, ensure_ascii=False))
    if problems:
        print("\nVALIDATOR: REJECTED, nothing sent")
        for p in problems:
            print(f"  - {p}")
        print(f"Question to PM: {final['clarifications'][0]}")
    elif final.get("status") == "ok":
        n = len(final.get("orders") or [])
        print(f"\nVALIDATOR: PASSED, {n} order{'s' if n != 1 else ''} would be sent")
    else:
        print(f"\nNo order: ticket status is {final.get('status')}")
        for q in final.get("clarifications") or []:
            print(f"Question to PM: {q}")


def intake(args):
    if args.ticket:
        raw, source = _read_ticket(args.ticket), "supplied, no API call"
    else:
        raw, source = _model_ticket(args.instruction, args.model), f"from {args.model}"
    final, problems = validate(raw, args.instruction, refdata=_refdata(args.db, args.band_pct))
    sent = final.get("status") == "ok" and bool(final.get("orders"))
    if args.json:
        print(json.dumps({"instruction": args.instruction, "source": source, "raw_ticket": raw,
                          "validator_problems": problems, "ticket": final, "sent": sent},
                         indent=2, ensure_ascii=False))
    else:
        _print_human(args.instruction, source, raw, final, problems)
    return 0 if sent else 2


def _desk_db(path):
    """The shared database file, built from the reference CSVs if it doesn't exist yet."""
    from deskai.db.build import DEFAULT_DB as BUILT, build
    path = path or BUILT
    if not os.path.exists(path):
        build(path).close()
    import duckdb
    return duckdb.connect(path)


def execute_cmd(args):
    import datetime as dt

    from deskai.execution.engine import execute
    from deskai.marketsim.simulate import simulate
    from deskai.tca.engine import order_tca

    con = _desk_db(args.db)
    ticket = _read_ticket(args.ticket)
    final, problems = validate(ticket, args.instruction, refdata=con)
    if problems or final.get("status") != "ok" or not final.get("orders"):
        print("Not executed: the validator did not pass this ticket.")
        for p in problems:
            print(f"  - {p}")
        for q in final.get("clarifications") or []:
            print(f"Question to PM: {q}")
        return 2
    date = dt.date.fromisoformat(args.date)
    n0 = con.execute("SELECT count(*) FROM orders").fetchone()[0]
    for k, o in enumerate(final["orders"], 1):
        if (o.get("action") or "NEW") != "NEW":
            print(f"order {k}: {o.get('action')} skipped (only NEW orders execute)")
            continue
        if str(o.get("quantity_unit") or "SHARES").upper() not in ("SHARES",):
            print(f"order {k}: {o.get('quantity_unit')} orders are not simulated in Phase 2 (shares only)")
            continue
        ticker = o["instrument"].strip().upper()
        if not con.execute("SELECT count(*) FROM market_bars WHERE ticker = ? AND trade_date = ?",
                           [ticker, date]).fetchone()[0]:
            simulate(con, [ticker], [date], seed=args.seed)
        algo = (o.get("algo") or "VWAP").upper()
        order = dict(order_id=f"ORD-{date:%Y%m%d}-{n0 + k:04d}", ticker=ticker, side=o["side"],
                     quantity=int(o["quantity"]), algo=algo, broker=args.broker,
                     max_participation_pct=o.get("max_participation_pct"), limit_price=o.get("limit_price"),
                     start_time=o.get("start_time"), end_time=o.get("end_time"))
        row, fills = execute(con, order, date, seed=args.seed)
        r = order_tca(con, row["order_id"])
        print(f"{row['order_id']}  {row['side']} {row['quantity']:,} {ticker} {algo} via {args.broker}"
              + ("" if o.get("algo") else " (no algo given: VWAP)"))
        print(f"  filled {row['filled_quantity']:,} ({r['fill_rate']:.0%}) in {len(fills)} fills, "
              f"avg {r['avg_price'] if r['avg_price'] is not None else float('nan'):,.2f}, arrival {r['arrival_price']:,.2f}")
        print(f"  shortfall {r['is_bps']:+.1f} bps (execution {r['is_execution_bps']:+.1f}, unfilled {r['is_opportunity_bps']:+.1f}); "
              f"vs VWAP {_bps(r['vs_vwap_bps'])}; vs close {_bps(r['vs_close_bps'])}  (positive = cost; SYNTHETIC market)")
    return 0


def _bps(x):
    return "n/a" if x is None else f"{x:+.1f} bps"


def tca_cmd(args):
    from deskai.tca.engine import compare, order_tca, ranking

    con = _desk_db(args.db)
    ids = [r[0] for r in con.execute("SELECT order_id FROM orders ORDER BY order_id").fetchall()]
    if not ids:
        print("No orders in the database yet: run deskai execute first.")
        return 1
    rows = [order_tca(con, i) for i in ids]
    if args.json:
        print(json.dumps({"orders": rows, "ranking": ranking(rows, by=args.by, metric=args.metric)},
                         indent=2, default=str))
        return 0
    print(f"{'order':18s} {'ticker':10s} {'side':12s} {'algo':5s} {'broker':9s} {'fill':>5s} "
          f"{'IS':>8s} {'vsVWAP':>8s} {'vsClose':>8s}")
    for r in rows:
        print(f"{r['order_id']:18s} {r['ticker']:10s} {r['side']:12s} {r['algo']:5s} {r['broker']:9s} "
              f"{r['fill_rate']:5.0%} {r['is_bps']:+8.1f} {_bps(r['vs_vwap_bps'])[:-4]:>8s} {_bps(r['vs_close_bps'])[:-4]:>8s}")
    rank = ranking(rows, by=args.by, metric=args.metric)
    print(f"\nRanking by {args.by}, {args.metric} (bps, positive = cost, notional-weighted, 95% CI):")
    for g in rank:
        ci = f"[{g['ci_low']:+.1f}, {g['ci_high']:+.1f}]" if g["ci_low"] is not None else "[n/a]"
        print(f"  {g['rank']}. {str(g['group']):10s} {g['mean_bps']:+7.1f}  {ci:18s} n={g['n']}"
              + ("" if g["enough_data"] else "  (too few orders to rank)"))
    if len(rank) >= 2:
        c = compare(rank[0], rank[-1])
        print(f"Best vs worst: {c['diff_bps']:+.1f} bps, "
              + ("significant" if c["significant"] else "NOT significant at 95%"))
    return 0


def recon_cmd(args):
    import datetime as dt

    from deskai.recon.books import build_books
    from deskai.recon.matcher import find_breaks, store

    con = _desk_db(args.db)
    date = dt.date.fromisoformat(args.date)
    ids = [r[0] for r in con.execute("SELECT order_id FROM blotter_orders WHERE trade_date = ? ORDER BY order_id",
                                     [date]).fetchall()]
    if not ids or args.rebuild:              # first run for this date: book it (clean) from the executions
        ids = build_books(con, date)
    if not ids:
        print(f"No filled orders on {date}: run deskai execute first.")
        return 1
    breaks = find_breaks(con, date)
    store(con, breaks)
    if args.json:
        print(json.dumps({"trade_date": str(date), "orders": len(ids), "breaks": breaks}, indent=2, default=str))
        return 0
    print(f"{date}: {len(ids)} orders reconciled (blotter and broker files vs. executions; SYNTHETIC)")
    if not breaks:
        print("No breaks.")
    for b in breaks:
        print(f"  {b['order_id']:16s} {b['exec_id'] or '':20s} {b['break_type']:15s} wrong: {b['wrong_side']:8s} "
              f"ours {b['our_value']} / broker {b['broker_value']} / correct {b['correct_value']}  "
              f"impact {b['cash_impact_local']:+,.2f} {b['currency']}  -> {b['recipient']}"
              + (" (compliance)" if b["compliance_relevant"] else ""))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="deskai", description="Execution-desk tools, measured by evals.")
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("intake", help="PM instruction -> validated order ticket")
    p.add_argument("instruction", help="the PM's free-text instruction")
    p.add_argument("--ticket", metavar="FILE", help="check this ticket (JSON file, or - for stdin) instead of calling the model")
    p.add_argument("--model", default="sonnet", help="sonnet (default), haiku, or a full model id")
    p.add_argument("--db", help="a built DuckDB file (python -m deskai.db.build); default: build in memory")
    p.add_argument("--band-pct", type=float, help="desk fat-finger band for HK/AU/US, %% (default 10)")
    p.add_argument("--json", action="store_true", help="print JSON")
    e = sub.add_parser("execute", help="validate a ticket, then fill it against SYNTHETIC market data")
    e.add_argument("instruction", help="the PM's instruction (the validator checks the ticket against it)")
    e.add_argument("--ticket", required=True, metavar="FILE", help="intake ticket JSON (or - for stdin)")
    e.add_argument("--broker", default="Broker A", help="a FICTIONAL broker: Broker A-E")
    e.add_argument("--date", default="2027-01-04", help="trading date to simulate (YYYY-MM-DD)")
    e.add_argument("--seed", type=int, default=7)
    e.add_argument("--db", help="database file (default data/deskai.duckdb, built if missing)")
    t = sub.add_parser("tca", help="transaction cost analysis of the executed orders")
    t.add_argument("--by", default="broker", choices=["broker", "algo", "ticker", "side"])
    t.add_argument("--metric", default="is_bps", choices=["is_bps", "vs_vwap_bps", "vs_close_bps"])
    t.add_argument("--db")
    t.add_argument("--json", action="store_true")
    r = sub.add_parser("recon", help="reconcile the blotter and broker files against the executions (code, no API call)")
    r.add_argument("--date", required=True, help="trade date (YYYY-MM-DD)")
    r.add_argument("--db")
    r.add_argument("--json", action="store_true")
    r.add_argument("--rebuild", action="store_true", help="re-book the blotter and broker files from the executions (clean)")
    args = ap.parse_args(argv)
    try:
        if args.command == "execute":
            return execute_cmd(args)
        if args.command == "tca":
            return tca_cmd(args)
        if args.command == "recon":
            return recon_cmd(args)
        return intake(args)
    except RuntimeError as e:  # API errors
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

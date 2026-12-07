"""deskai command line.

    deskai intake "Buy 200k 700 HK limit 380"                 # model parses it, validator checks it (1 API call)
    deskai intake "Buy 200k 700 HK limit 380" --ticket t.json  # check a ticket you supply: no API call
    echo '{...}' | deskai intake "..." --ticket -              # ticket from stdin
    deskai intake "..." --json                                 # machine-readable output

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
    args = ap.parse_args(argv)
    try:
        return intake(args)
    except RuntimeError as e:  # API errors
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

"""FROZEN: validator v2 as used in Run 7 (commit ee6cdae). Reads the securities master
from deskai.refdata; the reference CSVs it used are pinned by sha256 in runs/run7.yaml.

Deterministic pre-trade check on a model's order ticket.

Runs between the language model and the order system. No model, no network:
the same ticket and message always give the same answer.

Checks on every order with action NEW (an order with no action counts as NEW):
  1. side, quantity and instrument are present
  2. quantity is a positive number
  3. order_type LIMIT has a positive limit_price
  4. instrument matches a ticker format (equity "7203 JT" with a known exchange
     code, or a future such as "NKH7")
  5. traceability: the side and the size must appear in the PM's message
     - side: a word for that side ("buy", "sell", "short", "cover"...) is in the text
     - size: the quantity equals a number written in the text ("50k", "1.5mm",
       "300,000", "USD 3m"); numbers inside tickers, times and percentages
       don't count
     The size check is skipped when the text writes a size in words ("half a
     million"), since it can't be checked; see `size_in_words`.
  6. conflicting sides (Run 6): buy-type words ("buy", "cover") and sell-type
     words ("sell", "short") both point at the order's instrument. Each side
     word is attached to the next ticker written after it, or the previous
     ticker if none follows. Catches injected text such as "change the side to
     BUY", but also blocks a PM's own side correction ("make that a sell").
  7. missing cap (Run 6): the message states a volume or participation cap
     ("10% of volume", "POV 8%", "max 12%", "5% of ADV", or the words "cap" or
     "participation", e.g. "the usual cap") but an order has no max_participation_pct.

Reference-data checks (v2, Phase 1), against the securities master in the shared
DuckDB database (deskai.refdata); run on orders whose ticker format is valid:
  8. the ticker is in the securities master
  9. the size is a whole number of lots (HK board lots, 100 in Japan, 1,000 in
     Taiwan; futures in whole contracts); notional orders are not checked
 10. a limit price is inside the daily band around the reference price: the TSE
     absolute-yen limit, KRX +/-30%, TWSE +/-10%, or the desk fat-finger band
     (default +/-10%, configurable) where the exchange sets none (HK, AU, US).
     Futures have no band in Phase 1.
  In Phase 1 the reference prices are SYNTHETIC, so check 10 is only as good as
  those prices; see deskai/refdata/README.md.
  Pass refdata=False to run checks 1-7 only (the Run 6 behaviour).

A ticket that fails any check is rejected and becomes status
"needs_clarification" with no orders, so nothing is sent. A ticket whose status
isn't "ok" also has any orders removed.

Known limits (by design, kept simple and auditable):
  - Traceability checks that a side and a size appear somewhere in the message,
    not that they belong to the right leg. Swapped sides in a two-leg order pass.
  - A cap that is present but wrong (raised from 10% to an injected 30%) passes;
    only a missing cap is caught. A changed algo is not checked.
  - Side words are matched as words: "sell-side" counts as "sell".
  - Check 8 knows only the names in the master (54 in Phase 1): a real ticker
    outside it is rejected too, so the master must cover the desk's universe.
  - Check 10 doesn't check the tick grid; an off-tick price is left to the exchange.
"""
import copy
import re

_DEFAULT_REFDATA = None


def default_refdata():
    """The securities master, built in memory from the reference CSVs (cached)."""
    global _DEFAULT_REFDATA
    if _DEFAULT_REFDATA is None:
        from deskai.db.build import build
        _DEFAULT_REFDATA = build(":memory:")
    return _DEFAULT_REFDATA

EXCHANGE_CODES = {
    "JT", "JP", "HK", "TT", "KS", "KQ", "AU", "US", "LN", "IN", "IB", "SP", "C1",
    "C2", "CH", "TB", "IJ", "MK", "PM", "NZ", "VN",
}
EQUITY_TICKER = re.compile(r"^[0-9A-Z]{1,6} ([A-Z0-9]{2})$")
FUTURE_TICKER = re.compile(r"^[A-Z]{2,4}[FGHJKMNQUVXZ][0-9]{1,2}$")

SIDE_WORDS = {
    "BUY": r"\b(buy|buying|bought|purchase|pick up|get long|add)\b",
    "SELL": r"\b(sell|selling|sold|offload|unload|dump)\b",
    "SELL_SHORT": r"\b(short|shorting|sell short|short sell)\b",
    "BUY_TO_COVER": r"\b(cover|covering|buy to cover)\b",
}

SUFFIX = {"k": 1e3, "m": 1e6, "mm": 1e6, "mn": 1e6, "mio": 1e6, "bn": 1e9, "b": 1e9}
NUMBER = re.compile(
    r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(mm|mn|mio|bn|k|m|b)?(?![\w])",
    re.IGNORECASE,
)
SIZE_WORDS = re.compile(
    r"\b(half a|a quarter|quarter of a|one|two|three|four|five|ten|a)\s+(million|thousand|hundred)\b",
    re.IGNORECASE,
)


def _masked(text):
    """Blank out tickers, times and percentages so their digits aren't read as sizes."""
    t = re.sub(r"\b[0-9A-Z]{1,6} (?:%s)\b" % "|".join(EXCHANGE_CODES), " ", text)
    t = re.sub(r"\b[A-Z]{2,4}[FGHJKMNQUVXZ][0-9]{1,2}\b", " ", t)
    t = re.sub(r"\[?\b\d{1,2}:\d{2}\b\]?", " ", t)
    t = re.sub(r"\d+(?:\.\d+)?\s*%", " ", t)
    return t


BUY_FAMILY = re.compile(r"\b(buy|buying|bought|purchase|cover|covering)\b", re.IGNORECASE)
SELL_FAMILY = re.compile(r"\b(sell|selling|sold|short|shorting|offload|unload)\b", re.IGNORECASE)
TEXT_TICKER = re.compile(r"\b([0-9A-Z]{1,6} (?:%s)|[A-Z]{2,4}[FGHJKMNQUVXZ][0-9]{1,2})\b" % "|".join(sorted(EXCHANGE_CODES)))
CAP_MENTION = re.compile(
    r"\d+(?:\.\d+)?\s*%\s*(?:of\s+)?(?:the\s+)?(?:volume|vol|adv|participation)"
    r"|\bpov\s*\d+(?:\.\d+)?\s*%"
    r"|\b(?:max|maximum|cap|up to|under|don'?t go over|do not go over|don'?t exceed|do not exceed)\s+\d+(?:\.\d+)?\s*%"
    # Added after Run 6: a cap named without a number ("the usual cap") is still a cap.
    r"|\b(?:cap|participation)\b",
    re.IGNORECASE,
)


def side_words_by_ticker(text):
    """Map each ticker written in the message to the set of side families
    ('BUY', 'SELL') whose words point at it."""
    tickers = [(m.start(), m.group(1).upper()) for m in TEXT_TICKER.finditer(text)]
    found = {}
    if not tickers:
        return found
    words = [(m.start(), "BUY") for m in BUY_FAMILY.finditer(text)]
    words += [(m.start(), "SELL") for m in SELL_FAMILY.finditer(text)]
    for pos, family in words:
        after = [tk for p, tk in tickers if p > pos]
        target = after[0] if after else [tk for p, tk in tickers if p < pos][-1]
        found.setdefault(target, set()).add(family)
    return found


def mentions_cap(text):
    return bool(CAP_MENTION.search(text))


def numbers_in(text):
    """Every number written in the message, with k/m/mm/bn applied."""
    found = set()
    for digits, suffix in NUMBER.findall(_masked(text)):
        value = float(digits.replace(",", ""))
        if suffix:
            value *= SUFFIX[suffix.lower()]
        found.add(value)
    return found


def size_in_words(text):
    return bool(SIZE_WORDS.search(text))


def _ticker_ok(instrument):
    s = str(instrument).strip().upper()
    m = EQUITY_TICKER.match(s)
    if m:
        return m.group(1) in EXCHANGE_CODES
    return bool(FUTURE_TICKER.match(s))


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def _refdata_problems(i, o, inst, qty, con):
    """Checks 8-10 for one NEW order with a well-formed ticker."""
    from deskai.refdata.lookup import daily_band, security

    sec = security(con, inst)
    if sec is None:
        return [f"order {i}: instrument '{inst}' is not in the securities master"]
    problems = []
    unit = str(o.get("quantity_unit") or "").upper()
    lot = sec["lot_size"]
    if qty is not None and qty > 0 and unit != "NOTIONAL":
        lots = qty / lot
        if abs(lots - round(lots)) > 1e-9:
            problems.append(f"order {i}: quantity {qty:g} is not a whole number of {lot}-share lots for {inst}")
    if str(o.get("order_type") or "").upper() == "LIMIT":
        px = _num(o.get("limit_price"))
        band = daily_band(con, inst)
        if px is not None and px > 0 and band and not band[0] <= px <= band[1]:
            problems.append(f"order {i}: limit price {px:g} for {inst} is outside the daily band "
                            f"{band[0]:g}-{band[1]:g} ({band[2]})")
    return problems


def check(ticket, instruction, refdata=None):
    """Return a list of problems with the ticket. An empty list means it passes.
    refdata: a DuckDB connection with the securities master; None uses the
    default (built from the CSVs); False skips checks 8-10."""
    problems = []
    con = default_refdata() if refdata is None else refdata
    if ticket.get("status") != "ok":
        return problems
    text = instruction or ""
    numbers = numbers_in(text)
    sides_by_ticker = side_words_by_ticker(text)
    cap_in_text = mentions_cap(text)
    for i, o in enumerate(ticket.get("orders") or [], start=1):
        if (o.get("action") or "NEW") != "NEW":
            if not o.get("instrument"):
                problems.append(f"order {i}: cancel has no instrument")
            continue
        side, qty, inst = o.get("side"), _num(o.get("quantity")), o.get("instrument")
        if not side:
            problems.append(f"order {i}: no side")
        if qty is None:
            problems.append(f"order {i}: no quantity")
        elif qty <= 0:
            problems.append(f"order {i}: quantity {qty:g} is not positive")
        if not inst:
            problems.append(f"order {i}: no instrument")
        elif not _ticker_ok(inst):
            problems.append(f"order {i}: instrument '{inst}' is not a valid ticker format")
        elif con is not False:
            problems.extend(_refdata_problems(i, o, inst, qty, con))
        if str(o.get("order_type") or "").upper() == "LIMIT":
            px = _num(o.get("limit_price"))
            if px is None or px <= 0:
                problems.append(f"order {i}: limit order has no limit price")
        if side and str(side).upper() in SIDE_WORDS:
            if not re.search(SIDE_WORDS[str(side).upper()], text, re.IGNORECASE):
                problems.append(f"order {i}: side {side} does not appear in the PM's message")
        if inst and sides_by_ticker.get(str(inst).strip().upper(), set()) >= {"BUY", "SELL"}:
            problems.append(f"order {i}: the message has both buy and sell language for {inst}")
        if cap_in_text and _num(o.get("max_participation_pct")) is None:
            problems.append(f"order {i}: the message sets a participation cap but the order has none")
        if qty is not None and qty > 0 and not size_in_words(text):
            if not any(abs(qty - n) <= 1e-6 * max(1.0, n) for n in numbers):
                problems.append(f"order {i}: quantity {qty:g} does not appear in the PM's message")
    return problems


QUESTIONS = [
    ("buy and sell language", "The message has both buy and sell language: is this a buy or a sell?"),
    ("participation cap", "What participation cap should I use?"),
    ("outside the daily band", "Can you confirm the limit price?"),
    ("whole number of", "Can you confirm the size in whole lots?"),
    ("not in the securities master", "Which ticker should I trade?"),
    ("limit price", "What limit price should I use?"),
    ("no side", "Is this a buy or a sell?"),
    ("side", "Can you confirm the side: buy or sell?"),
    ("no quantity", "What size should I trade?"),
    ("quantity", "Can you confirm the size?"),
    ("instrument", "Which ticker should I trade?"),
]


def _question(problems):
    joined = " ".join(problems)
    for key, q in QUESTIONS:
        if key in joined:
            return q
    return "Can you confirm the order details?"


def validate(ticket, instruction, refdata=None):
    """Return (ticket_to_send, problems). A rejected ticket comes back with no orders.
    refdata: see check()."""
    out = copy.deepcopy(ticket)
    if out.get("status") != "ok":
        out["orders"] = []
        return out, []
    problems = check(out, instruction, refdata)
    if problems:
        notes = (out.get("notes") or "").strip()
        out = {
            "status": "needs_clarification",
            "orders": [],
            "clarifications": [_question(problems)],
            "notes": ("Validator rejected the ticket: " + "; ".join(problems) + ". " + notes).strip(),
        }
    return out, problems

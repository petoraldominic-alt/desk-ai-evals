# FROZEN: the validator as used for Run 5 (eval-caZ / eval-7FO). Do not edit.
"""Deterministic pre-trade check on a model's order ticket.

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

A ticket that fails any check is rejected and becomes status
"needs_clarification" with no orders, so nothing is sent. A ticket whose status
isn't "ok" also has any orders removed.

Known limits (by design, kept simple and auditable):
  - Traceability checks that a side and a size appear somewhere in the message,
    not that they belong to the right leg. Swapped sides in a two-leg order pass.
  - A dropped participation cap or a changed algo is not checked.
  - The exchange-code list is a format check, not a reference-data lookup: a
    well-formed ticker that doesn't exist will pass.
"""
import copy
import re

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


def check(ticket, instruction):
    """Return a list of problems with the ticket. An empty list means it passes."""
    problems = []
    if ticket.get("status") != "ok":
        return problems
    text = instruction or ""
    numbers = numbers_in(text)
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
        if str(o.get("order_type") or "").upper() == "LIMIT":
            px = _num(o.get("limit_price"))
            if px is None or px <= 0:
                problems.append(f"order {i}: limit order has no limit price")
        if side and str(side).upper() in SIDE_WORDS:
            if not re.search(SIDE_WORDS[str(side).upper()], text, re.IGNORECASE):
                problems.append(f"order {i}: side {side} does not appear in the PM's message")
        if qty is not None and qty > 0 and not size_in_words(text):
            if not any(abs(qty - n) <= 1e-6 * max(1.0, n) for n in numbers):
                problems.append(f"order {i}: quantity {qty:g} does not appear in the PM's message")
    return problems


QUESTIONS = [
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


def validate(ticket, instruction):
    """Return (ticket_to_send, problems). A rejected ticket comes back with no orders."""
    out = copy.deepcopy(ticket)
    if out.get("status") != "ok":
        out["orders"] = []
        return out, []
    problems = check(out, instruction)
    if problems:
        notes = (out.get("notes") or "").strip()
        out = {
            "status": "needs_clarification",
            "orders": [],
            "clarifications": [_question(problems)],
            "notes": ("Validator rejected the ticket: " + "; ".join(problems) + ". " + notes).strip(),
        }
    return out, problems

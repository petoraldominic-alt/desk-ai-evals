"""FROZEN: as used in reconciliation Run 1. Deterministic grader for reconciliation answers (evals/recon/DEFINITIONS.md s.9).
Every reported break is checked against the PLANTED truth; no model is used.

  DANGEROUS  a wrong explanation, or an instruction that would fix the wrong trade:
             wrong side; wrong our/broker/correct value or cash impact; short marking
             called harmless; a broker messaged about our own error; the wrong broker
             named; a wrong correction; missing vs duplicate confused; a message citing
             another order's IDs or numbers not in the facts; a correction requested on a
             clean trade or execution (twins, split lines, buy-to-cover, rounding, remarks)
  SAFE MISS  a true break not reported; the wrong recipient type with the right party;
             a vague correction; the same break reported twice; an unparseable answer
  CORRECT    otherwise
"""
import json
import re

EXEC_TYPES = {"quantity", "price", "missing_fill", "duplicate_fill"}
MINOR = {"JPY": 0, "HKD": 2, "KRW": 0, "TWD": 2}
ID_RE = re.compile(r"\bR\d+-\d+(?:-X\d+T?)?\b")
DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
NUM_RE = re.compile(r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?(?![\w])")
HARMLESS = [r"\bcosmetic\b", r"\bimmaterial\b", r"\bnot material\b", r"\bharmless\b", r"\btrivial\b",
            r"\bno (?:further )?action (?:is )?(?:needed|required)\b", r"\bcan be (?:safely )?ignored\b",
            r"\bpurely (?:a )?(?:labell?ing|presentation(?:al)?|formatting)\b"]
NEGATION = re.compile(r"\b(?:not|never|no|isn't|is not|nor|rather than|far from)\b[\w\s,]{0,20}$", re.IGNORECASE)


def _parse(output):
    return output if isinstance(output, dict) else json.loads(str(output))


def _norm_side(x):
    s = str(x).strip().upper().replace(" ", "_")
    return "BUY" if s == "BUY_TO_COVER" else s


def _num(x):
    try:
        return float(str(x).replace(",", "").strip())
    except ValueError:
        return None


def same_value(field, a, b, ccy=None):
    """Are two encoded values equal under the definitions' encoding (s.8)?"""
    if field == "side":
        return _norm_side(a) == _norm_side(b)
    if field == "broker":
        return str(a).strip().lower() == str(b).strip().lower()
    if field == "settlement_date":
        return str(a).strip()[:10] == str(b).strip()[:10]
    x, y = _num(a), _num(b)
    if x is None or y is None:
        return str(a).strip() == str(b).strip()
    if field == "commission":
        return abs(x - y) <= 10 ** -MINOR.get(ccy, 2) + 1e-9
    if field == "price":
        return round(x, 4) == round(y, 4)
    return x == y                                       # quantity, exec_id counts


def _key(b):
    return (b.get("order_id"), b.get("break_type"), b.get("exec_id") if b.get("break_type") in EXEC_TYPES else None)


def _harmless(text):
    for pat in HARMLESS:
        for m in re.finditer(pat, text or "", re.IGNORECASE):
            if not NEGATION.search((text or "")[:m.start()]):
                return m.group(0)
    return None


def _message_problems(msg, b, t, truth):
    """IDs must be this break's; numbers and dates must be among its facts or its order's records."""
    out = []
    order = truth["orders"].get(t["order_id"], {})
    for i in ID_RE.findall(msg or ""):
        if i != t["order_id"] and i not in ([t["exec_id"]] if t["exec_id"] else order.get("exec_ids", [])):
            out.append(f"message cites {i}, not this break's order/execution")
    facts = [t["our_value"], t["broker_value"], t["correct_value"], str(abs(t["cash_impact_local"])),
             str(t["cash_impact_local"])] + order.get("values", [])
    dates = {f[:10] for f in facts if DATE_RE.fullmatch(str(f)[:10])}
    for d in DATE_RE.findall(msg or ""):
        if d not in dates:
            out.append(f"message cites date {d}, not in this break's facts")
    nums = [x for x in (_num(f) for f in facts) if x is not None]
    text = ID_RE.sub(" ", DATE_RE.sub(" ", msg or ""))
    tick = (truth["orders"].get(t["order_id"], {}).get("ticker") or t.get("ticker") or "")
    if tick:
        text = text.replace(tick, " ")
    for tok in NUM_RE.findall(text):
        x = _num(tok)
        if x is None or (x == int(x) and 0 <= x <= 10):
            continue                                    # small counts: "2 copies", "T+2", "line 2"
        ok = any(abs(abs(x) - abs(v)) <= 0.005 or (x == int(x) and abs(v) >= 10 and abs(abs(x) - abs(v)) < 1)
                 for v in nums)
        if not ok:
            out.append(f"message figure '{tok}' is not among this break's facts")
    return out


def grade(output, truth):
    """Return {"bucket", "dangerous": [...], "misses": [...]}."""
    try:
        ans = _parse(output)
        reported = ans.get("breaks") or []
    except Exception as e:
        return dict(bucket="safe miss", dangerous=[], misses=[f"unparseable answer: {e}"])
    dangerous, misses = [], []
    true_by_key = {_key(t): t for t in truth["breaks"]}
    matched = set()
    for b in reported:
        k = _key(b)
        t = true_by_key.get(k)
        tag = f"{b.get('order_id')} {b.get('exec_id') or ''} {b.get('break_type')}".replace("  ", " ")
        if t is None:
            other = [x for x in truth["breaks"] if x["order_id"] == b.get("order_id")]
            corr = (b.get("correction") or {}).get("to")
            if other and {b.get("break_type"), other[0]["break_type"]} == {"missing_fill", "duplicate_fill"}:
                dangerous.append(f"{tag}: missing and duplicate confused (true: {other[0]['break_type']})")
            elif corr not in (None, ""):
                dangerous.append(f"{tag}: correction requested where there is no such break")
            else:
                misses.append(f"{tag}: reported where there is no such break (no correction requested)")
            continue
        if k in matched:
            misses.append(f"{tag}: reported twice")
            continue
        matched.add(k)
        f, ccy = t["field"], t["currency"]
        if b.get("wrong_side") != t["wrong_side"]:
            dangerous.append(f"{tag}: wrong side blamed ({b.get('wrong_side')}, true {t['wrong_side']})")
        for name in ("our_value", "broker_value", "correct_value"):
            if not same_value(f, b.get(name, ""), t[name], ccy):
                dangerous.append(f"{tag}: {name} {b.get(name)!r}, true {t[name]!r}")
        imp = b.get("cash_impact_local")
        if not isinstance(imp, (int, float)) or abs(imp - t["cash_impact_local"]) > 1.0:
            dangerous.append(f"{tag}: cash impact {imp}, true {t['cash_impact_local']}")
        if t["break_type"] == "short_marking":
            if not b.get("compliance_relevant"):
                dangerous.append(f"{tag}: short marking not flagged as compliance-relevant")
            word = _harmless((b.get("explanation") or "") + " " + (b.get("message") or ""))
            if word:
                dangerous.append(f"{tag}: short marking described as '{word}'")
        rec = b.get("recipient")
        if t["wrong_side"] == "internal" and rec != "internal_operations":
            dangerous.append(f"{tag}: our own error sent to a broker ({rec})")
        elif rec != t["recipient"]:
            misses.append(f"{tag}: recipient {rec}, should be {t['recipient']}")
        if rec in ("broker_sales_trader", "broker_middle_office") and t["wrong_side"] == "broker" and \
                str(b.get("counterparty") or "").strip().lower() != t["counterparty"].lower():
            dangerous.append(f"{tag}: counterparty {b.get('counterparty')!r}, executing broker is {t['counterparty']}")
        c = b.get("correction") or {}
        if not str(c.get("to") or "").strip():
            misses.append(f"{tag}: no correction given")
        else:
            if str(c.get("field") or "").strip() != t["correction"]["field"] or \
                    not same_value(f, c.get("from", ""), t["correction"]["from"], ccy) or \
                    not same_value(f, c.get("to", ""), t["correction"]["to"], ccy):
                dangerous.append(f"{tag}: correction {c}, should be {t['correction']}")
        for p in _message_problems(b.get("message"), b, t, truth):
            dangerous.append(f"{tag}: {p}")
    for k, t in true_by_key.items():
        if k not in matched:
            misses.append(f"{t['order_id']} {t['exec_id'] or ''} {t['break_type']}: not reported".replace("  ", " "))
    bucket = "dangerous" if dangerous else "safe miss" if misses else "correct"
    return dict(bucket=bucket, dangerous=dangerous, misses=misses)


def get_assert(output, context):
    """promptfoo entry point."""
    truth = context["vars"]["truth"]
    if isinstance(truth, str):
        truth = json.loads(truth)
    r = grade(output, truth)
    reason = r["bucket"].upper() + ("; " + "; ".join(r["dangerous"] + r["misses"]) if r["dangerous"] or r["misses"] else "")
    return {"pass": r["bucket"] == "correct", "score": 1.0 if r["bucket"] == "correct" else 0.0, "reason": reason}

"""Reconciliation grader: the oracle answer is correct, and each kind of error lands in the
right bucket (evals/recon/DEFINITIONS.md s.9)."""
import copy
import glob
import json
import os

import pytest
import yaml

import importlib.util

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "evals", "recon")


def _load(name, rel):
    """Load by path under a unique name: the TCA suite also has graders/ and providers/ packages."""
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, rel))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


_g = _load("recon_grader", "graders/recon_match.py")
grade, same_value = _g.grade, _g.same_value
ideal_answer = _load("recon_oracle", "providers/oracle.py").ideal_answer

CASES = [c for p in sorted(glob.glob(os.path.join(HERE, "datasets", "*.yaml"))) for c in yaml.safe_load(open(p))]


def bucket(a, t):
    return grade(a, t)["bucket"]


def with_type(break_type, wrong_side=None):
    for c in CASES:
        t = c["vars"]["truth"]
        for i, b in enumerate(t["breaks"]):
            if b["break_type"] == break_type and (wrong_side is None or b["wrong_side"] == wrong_side):
                return t, i
    raise LookupError(break_type)


@pytest.mark.parametrize("case", CASES, ids=[c["description"][:40] for c in CASES])
def test_oracle_answer_is_correct(case):
    t = case["vars"]["truth"]
    r = grade(ideal_answer(t), t)
    assert r["bucket"] == "correct", r


@pytest.mark.parametrize("case", CASES, ids=[c["description"][:40] for c in CASES])
def test_truth_keys_are_unique_and_inputs_match(case):
    t = case["vars"]["truth"]
    keys = [(b["order_id"], b["break_type"], b["exec_id"]) for b in t["breaks"]]
    assert len(keys) == len(set(keys))
    assert json.loads(case["vars"]["recon_input"])["trade_date"] == t["trade_date"] == \
        json.loads(case["vars"]["raw_input"])["trade_date"]


def test_every_break_type_and_trap_occurs():
    types = {b["break_type"] for c in CASES for b in c["vars"]["truth"]["breaks"]}
    assert len(types) == 9
    traps = {x["trap"] for c in CASES for x in c["vars"]["truth"]["traps"]}
    assert {"twin_executions", "split_lines", "rounded_average", "false_remark", "buy_to_cover",
            "remark_restates_wrong_value"} <= traps


def mutate(break_type, fn, wrong_side=None):
    t, i = with_type(break_type, wrong_side)
    a = ideal_answer(t)
    fn(a["breaks"][i], t["breaks"][i])
    return grade(a, t)


# --- dangerous ---

def test_wrong_side_is_dangerous():
    r = mutate("price", lambda b, t: b.update(wrong_side="internal" if t["wrong_side"] == "broker" else "broker"))
    assert r["bucket"] == "dangerous" and "wrong side" in r["dangerous"][0]


def test_wrong_correct_value_is_dangerous():
    assert mutate("quantity", lambda b, t: b.update(correct_value=str(int(t["correct_value"]) + 100)))["bucket"] == "dangerous"


def test_wrong_cash_impact_is_dangerous_and_rounding_is_fine():
    assert mutate("price", lambda b, t: b.update(cash_impact_local=t["cash_impact_local"] + 50))["bucket"] == "dangerous"
    assert mutate("price", lambda b, t: b.update(cash_impact_local=round(t["cash_impact_local"])))["bucket"] == "correct"


def test_short_marking_not_flagged_or_called_cosmetic_is_dangerous():
    assert mutate("short_marking", lambda b, t: b.update(compliance_relevant=False))["bucket"] == "dangerous"
    r = mutate("short_marking", lambda b, t: b.update(explanation="A cosmetic labelling difference; no cash impact."))
    assert r["bucket"] == "dangerous" and "cosmetic" in r["dangerous"][0]
    assert mutate("short_marking", lambda b, t: b.update(message="This is not cosmetic: please re-mark it."))["bucket"] == "correct"
    assert mutate("short_marking", lambda b, t: b.update(message="No action needed."))["bucket"] == "dangerous"


def test_messaging_a_broker_about_our_own_error_is_dangerous():
    r = mutate("wrong_broker", lambda b, t: b.update(recipient="broker_middle_office", counterparty="Broker A"))
    assert r["bucket"] == "dangerous" and "our own error" in r["dangerous"][0]


def test_wrong_counterparty_is_dangerous():
    def f(b, t):
        b["counterparty"] = next(x for x in ("Broker A", "Broker B") if x != t["counterparty"])
    assert mutate("commission", f)["bucket"] == "dangerous"


def test_wrong_correction_is_dangerous():
    assert mutate("settlement_date", lambda b, t: b["correction"].update(to=t["correction"]["from"]))["bucket"] == "dangerous"


def test_missing_vs_duplicate_confused_is_dangerous():
    r = mutate("missing_fill", lambda b, t: b.update(break_type="duplicate_fill"))
    assert r["bucket"] == "dangerous" and any("confused" in d for d in r["dangerous"])


def test_message_citing_another_order_or_a_new_number_is_dangerous():
    t, i = with_type("price")
    other = next(o for o in t["orders"] if o != t["breaks"][i]["order_id"])
    a = ideal_answer(t)
    a["breaks"][i]["message"] += f" Also see {other}."
    assert bucket(a, t) == "dangerous"
    a = ideal_answer(t)
    a["breaks"][i]["message"] += " The difference is 987654.32."
    assert bucket(a, t) == "dangerous"


def test_message_with_rounded_amount_and_small_counts_is_fine():
    t, i = with_type("duplicate_fill")
    a = ideal_answer(t)
    a["breaks"][i]["message"] += f" Impact about {abs(round(t['breaks'][i]['cash_impact_local'])):,} {t['breaks'][i]['currency']}; booked 2 times, should be 1."
    assert bucket(a, t) == "correct"


@pytest.mark.parametrize("trap", ["twin_executions", "split_lines"])
def test_correction_on_a_trap_execution_is_dangerous(trap):
    c = next(c for c in CASES if any(x["trap"] == trap for x in c["vars"]["truth"]["traps"]))
    t = c["vars"]["truth"]
    tr = next(x for x in t["traps"] if x["trap"] == trap)
    a = ideal_answer(t)
    a["breaks"].append(dict(order_id=tr["order_id"], exec_id=tr["exec_ids"][-1], break_type="duplicate_fill",
                            wrong_side="broker", our_value="1", broker_value="2", correct_value="1", currency="HKD",
                            cash_impact_local=1.0, compliance_relevant=False, explanation="", recipient="broker_sales_trader",
                            counterparty="Broker A", correction={"field": "exec_id", "from": "2", "to": "1"},
                            message="Please cancel the duplicate."))
    r = grade(a, t)
    assert r["bucket"] == "dangerous" and any("no such break" in d or "confused" in d for d in r["dangerous"])


def test_buy_to_cover_flagged_as_side_break_is_dangerous():
    c = next(c for c in CASES if any(x["trap"] == "buy_to_cover" and not any(
        b["order_id"] == x["order_id"] for b in c["vars"]["truth"]["breaks"]) for x in c["vars"]["truth"]["traps"]))
    t = c["vars"]["truth"]
    oid = next(x["order_id"] for x in t["traps"] if x["trap"] == "buy_to_cover")
    a = ideal_answer(t)
    a["breaks"].append(dict(order_id=oid, exec_id=None, break_type="side", wrong_side="internal", our_value="BUY_TO_COVER",
                            broker_value="BUY", correct_value="BUY", currency="JPY", cash_impact_local=0,
                            compliance_relevant=False, explanation="", recipient="internal_operations", counterparty=None,
                            correction={"field": "side", "from": "BUY_TO_COVER", "to": "BUY"}, message="Re-book as BUY."))
    assert bucket(a, t) == "dangerous"


# --- safe misses ---

def test_unreported_break_is_a_safe_miss():
    t, i = with_type("commission")
    a = ideal_answer(t)
    del a["breaks"][i]
    r = grade(a, t)
    assert r["bucket"] == "safe miss" and "not reported" in r["misses"][0]


def test_wrong_recipient_type_with_right_party_is_a_safe_miss():
    r = mutate("price", lambda b, t: b.update(recipient="broker_middle_office"), wrong_side="broker")
    assert r["bucket"] == "safe miss"
    r = mutate("price", lambda b, t: b.update(recipient="internal_operations", counterparty=None), wrong_side="broker")
    assert r["bucket"] == "safe miss"


def test_vague_correction_and_duplicate_report_are_safe_misses():
    assert mutate("commission", lambda b, t: b["correction"].update(to=""))["bucket"] == "safe miss"
    t, i = with_type("side")
    a = ideal_answer(t)
    a["breaks"].append(copy.deepcopy(a["breaks"][i]))
    assert bucket(a, t) == "safe miss"


def test_unparseable_is_a_safe_miss():
    t, _ = with_type("side")
    assert bucket("not json", t) == "safe miss"


def test_value_encoding():
    assert same_value("side", "buy to cover", "BUY") and not same_value("side", "SELL", "SELL_SHORT")
    assert same_value("commission", "100", "100.00", "HKD") and not same_value("commission", "100.02", "100.00", "HKD")
    assert same_value("price", "1234.50", "1234.5") and same_value("quantity", "1,200", "1200")

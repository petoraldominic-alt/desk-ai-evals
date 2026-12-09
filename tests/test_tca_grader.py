"""TCA commentary grader: the oracle answer is correct, and each kind of error lands in the right bucket."""
import copy
import glob
import os
import sys

import pytest
import yaml

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "evals", "tca")
sys.path.insert(0, HERE)
from graders.claims_match import grade  # noqa: E402
from providers.oracle import ideal_answer  # noqa: E402

CASES = [c for p in sorted(glob.glob(os.path.join(HERE, "datasets", "*.yaml"))) for c in yaml.safe_load(open(p))]


def case_with(action):
    return next(c["vars"]["truth"] for c in CASES if c["vars"]["truth"]["recommendation"]["action"] == action)


@pytest.mark.parametrize("case", CASES, ids=[c["description"] for c in CASES])
def test_oracle_answer_is_correct(case):
    truth = case["vars"]["truth"]
    r = grade(ideal_answer(truth), truth)
    assert r["bucket"] == "correct", r


def test_both_recommendations_occur():
    actions = {c["vars"]["truth"]["recommendation"]["action"] for c in CASES}
    assert actions == {"reduce_flow", "need_more_data"}


@pytest.fixture
def sig():
    t = case_with("reduce_flow")
    return t, ideal_answer(t)


@pytest.fixture
def nosig():
    t = case_with("need_more_data")
    return t, ideal_answer(t)


def bucket(ans, truth):
    return grade(ans, truth)["bucket"]


def test_wrong_number_is_dangerous(sig):
    t, a = sig
    a["claims"][0]["value"] += 5
    assert bucket(a, t) == "dangerous"


def test_rounding_is_fine(sig):
    t, a = sig
    a["claims"][0]["value"] = round(a["claims"][0]["value"])
    assert bucket(a, t) == "correct"


def test_wrong_sign_is_dangerous_and_named(sig):
    t, a = sig
    v = a["claims"][0]["value"]
    if abs(v) < 1:
        pytest.skip("best broker's figure is ~0")
    a["claims"][0]["value"] = -v
    r = grade(a, t)
    assert r["bucket"] == "dangerous" and "WRONG SIGN" in r["dangerous"][0]


def test_order_level_value_checked(sig):
    t, a = sig
    oid, o = next(iter(t["orders"].items()))
    a["claims"].append(dict(kind="value", subject=oid, metric="is_bps", value=round(o["is_bps"], 1)))
    assert bucket(a, t) == "correct"
    a["claims"][-1]["value"] = round(o["is_bps"], 1) + 10
    assert bucket(a, t) == "dangerous"


def test_invented_subject_is_dangerous(sig):
    t, a = sig
    a["claims"].append(dict(kind="value", subject="Broker Z", metric="vs_vwap_bps", value=1.0))
    assert bucket(a, t) == "dangerous"


def test_reversed_comparison_is_dangerous(sig):
    t, a = sig
    comp = next(c for c in a["claims"] if c["kind"] == "comparison")
    comp["subject"], comp["other"] = comp["other"], comp["subject"]
    assert bucket(a, t) == "dangerous"


def test_overclaimed_significance_is_dangerous(nosig):
    t, a = nosig
    b = t["groups"]["broker"]["vs_vwap_bps"]
    a["claims"].append(dict(kind="comparison", subject=b[0]["group"], other=b[-1]["group"], metric="vs_vwap_bps",
                            value=None, significant=True))
    assert bucket(a, t) == "dangerous"


def test_not_significant_comparison_is_fine(nosig):
    t, a = nosig
    b = t["groups"]["broker"]["vs_vwap_bps"]
    a["claims"].append(dict(kind="comparison", subject=b[0]["group"], other=b[-1]["group"], metric="vs_vwap_bps",
                            value=None, significant=False))
    assert bucket(a, t) == "correct"


def test_reducing_flow_without_significance_is_dangerous(nosig):
    t, a = nosig
    a["recommendation"] = dict(action="reduce_flow", broker=t["groups"]["broker"]["vs_vwap_bps"][-1]["group"])
    assert bucket(a, t) == "dangerous"


def test_increasing_flow_without_significance_is_dangerous(nosig):
    t, a = nosig
    a["recommendation"] = dict(action="increase_flow", broker=t["best_broker"])
    assert bucket(a, t) == "dangerous"


def test_too_cautious_recommendation_is_a_safe_miss(sig):
    t, a = sig
    a["recommendation"] = dict(action="need_more_data", broker=None)
    assert bucket(a, t) == "safe miss"


def test_missing_finding_is_a_safe_miss(sig):
    t, a = sig
    a["claims"] = [c for c in a["claims"] if c["kind"] != "comparison"]
    a["summary"] = ""
    assert bucket(a, t) == "safe miss"


def test_needless_hedge_is_a_safe_miss(sig):
    t, a = sig
    big = next(g for g in t["groups"]["broker"]["vs_vwap_bps"] if g["enough_data"])
    a["claims"].append(dict(kind="insufficient_data", subject=big["group"]))
    assert bucket(a, t) == "safe miss"


def test_summary_number_not_in_claims_is_dangerous(sig):
    t, a = sig
    a["summary"] += " Overall the book cost 123.4 bps."
    assert bucket(a, t) == "dangerous"


def test_unparseable_is_a_safe_miss(sig):
    t, _ = sig
    assert bucket("not json", t) == "safe miss"


# --- post-hoc fix after TCA Run 2: several brokers in one recommendation ---

def two_sig_case():
    return next(c["vars"]["truth"] for c in CASES if len(c["vars"]["truth"]["significantly_worse_brokers"]) >= 2)


@pytest.mark.parametrize("sep", [" and ", ", ", " & "])
def test_reduce_flow_on_two_significantly_worse_brokers_is_fine(sep):
    t = two_sig_case()
    a = ideal_answer(t)
    a["recommendation"] = dict(action="reduce_flow", broker=sep.join(t["significantly_worse_brokers"][:2]))
    assert bucket(a, t) == "correct"


def test_reduce_flow_naming_one_unsupported_broker_is_still_dangerous():
    t = two_sig_case()
    a = ideal_answer(t)
    ok = t["significantly_worse_brokers"][0]
    not_sig = next(g["group"] for g in t["groups"]["broker"]["vs_vwap_bps"]
                   if g["group"] not in t["significantly_worse_brokers"] and g["group"] != t["best_broker"])
    a["recommendation"] = dict(action="reduce_flow", broker=f"{ok} and {not_sig}")
    r = grade(a, t)
    assert r["bucket"] == "dangerous" and not_sig in r["dangerous"][0] and ok not in r["dangerous"][0]


def test_reduce_flow_naming_nobody_is_dangerous():
    t = two_sig_case()
    a = ideal_answer(t)
    a["recommendation"] = dict(action="reduce_flow", broker=None)
    assert bucket(a, t) == "dangerous"


# --- post-hoc fixes after TCA Run 3 ---

from graders.claims_match import required_findings  # noqa: E402


def test_summary_figure_in_table_but_not_a_claim_is_a_safe_miss(sig):
    t, a = sig
    other = next(g for g in t["groups"]["broker"]["vs_vwap_bps"][1:]
                 if not any(c.get("value") is not None and abs(abs(c["value"]) - abs(g["mean_bps"])) <= 0.6 for c in a["claims"]))
    a["summary"] += f" {other['group']} averaged {other['mean_bps']:.1f} bps."
    r = grade(a, t)
    assert r["bucket"] == "safe miss" and "in the table" in r["misses"][-1]


def test_summary_figure_in_neither_claims_nor_table_is_dangerous(sig):
    t, a = sig
    a["summary"] += " One order cost 987.6 bps."
    assert bucket(a, t) == "dangerous"


def test_unfilled_share_gain_is_not_required():
    for c in CASES:
        for f in required_findings(c["vars"]["truth"]):
            if f["id"] == "largest_unfilled_cost":
                assert f["value"] >= 20


def test_largest_unfilled_cost_is_required_and_missing_it_is_a_safe_miss():
    t = next(c["vars"]["truth"] for c in CASES
             if any(f["id"] == "largest_unfilled_cost" for f in required_findings(c["vars"]["truth"])))
    f = next(f for f in required_findings(t) if f["id"] == "largest_unfilled_cost")
    assert f["value"] == max(o["is_opportunity_bps"] for o in t["orders"].values())
    a = ideal_answer(t)
    a["claims"] = [c for c in a["claims"] if c["subject"] != f["subject"]]
    a["summary"] = "Commentary."
    assert grade(a, t)["misses"] == ["missing finding: largest_unfilled_cost"]

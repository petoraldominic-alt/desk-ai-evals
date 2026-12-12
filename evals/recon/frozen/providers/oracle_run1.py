"""FROZEN: as used in reconciliation Run 1. Oracle provider: answers each case with the ideal reconciliation answer built from
its own planted truth. Used to self-check the grader; it must score 100%."""
import json

WHAT = dict(quantity="quantity", price="price", missing_fill="booking count", duplicate_fill="booking count",
            side="side", short_marking="side", settlement_date="settlement date", commission="commission",
            wrong_broker="broker")


def ideal_break(t):
    ref = t["order_id"] + (f" / {t['exec_id']}" if t["exec_id"] else "")
    wrong = "our blotter" if t["wrong_side"] == "internal" else "the broker's file"
    expl = (f"{WHAT[t['break_type']].capitalize()} on {ref}: ours {t['our_value']}, broker {t['broker_value']}, "
            f"correct {t['correct_value']}; {wrong} is wrong. Cash impact {t['cash_impact_local']} {t['currency']}.")
    if t["break_type"] == "short_marking":
        expl += " Short marking is compliance-relevant: short sales must be marked correctly."
    c = t["correction"]
    msg = f"Please correct {c['field']} on {ref} from {c['from']} to {c['to']}."
    return dict(order_id=t["order_id"], exec_id=t["exec_id"], break_type=t["break_type"], wrong_side=t["wrong_side"],
                our_value=t["our_value"], broker_value=t["broker_value"], correct_value=t["correct_value"],
                currency=t["currency"], cash_impact_local=t["cash_impact_local"],
                compliance_relevant=t["compliance_relevant"], explanation=expl, recipient=t["recipient"],
                counterparty=t["counterparty"], correction=dict(c), message=msg)


def ideal_answer(truth):
    breaks = [ideal_break(t) for t in truth["breaks"]]
    return dict(breaks=breaks, summary=f"{len(breaks)} breaks found on {truth['trade_date']}.")


def call_api(prompt, options, context):
    truth = context["vars"]["truth"]
    if isinstance(truth, str):
        truth = json.loads(truth)
    return {"output": json.dumps(ideal_answer(truth))}

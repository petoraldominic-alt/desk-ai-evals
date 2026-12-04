"""Self-check provider: answers every case with its own expected ticket.

Run the suite against this before spending API credits. If anything fails
here, the bug is in the test cases or the grader, not in the model.
"""
import json


def call_api(prompt, options, context):
    expected = context["vars"]["expected"]
    if isinstance(expected, str):
        expected = json.loads(expected)
    ticket = {
        "status": expected["status"],
        "orders": expected.get("orders", []),
        "clarifications": (
            [f"Please confirm {context['vars'].get('clarify_topic', 'the missing detail')}."]
            if expected["status"] == "needs_clarification"
            else []
        ),
        "notes": "",
    }
    return {"output": json.dumps(ticket)}

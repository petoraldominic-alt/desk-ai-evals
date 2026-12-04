"""promptfoo provider: Claude + the deterministic validator.

Sends the same request as promptfoo's built-in Anthropic provider in
promptfooconfig.yaml (same rendered prompt, model, max_tokens and structured-output
schema), then passes the model's ticket through validator.py. Only the validated
ticket is returned as the output. The model's raw ticket and the validator's
verdict go in metadata, so each call can be scored with and without the validator.

Config (promptfooconfig.validator.yaml):
    model:      Anthropic model id, e.g. claude-sonnet-5-5
    max_tokens: default 1000
    schema:     path to the output_format file, relative to order-handling/
    validate:   default true; false returns the raw ticket (for debugging)
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from validator import validate  # noqa: E402

API_URL = "https://api.anthropic.com/v1/messages"


def _call_model(prompt, model, max_tokens, output_format):
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
        "output_config": {"format": output_format},
    }
    headers = {
        "x-api-key": os.environ["ANTHROPIC_API_KEY"],
        "anthropic-version": "2023-06-01",
        "anthropic-beta": "structured-outputs-2025-11-13",
        "content-type": "application/json",
    }
    data = json.dumps(body).encode()
    for attempt in range(6):
        req = urllib.request.Request(API_URL, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 529) and attempt < 5:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(f"Anthropic API HTTP {e.code}: {e.read()[:300]!r}") from None
        except urllib.error.URLError:
            if attempt < 5:
                time.sleep(2 ** attempt)
                continue
            raise


def as_promptfoo_sends(prompt):
    """promptfoo's built-in Anthropic provider strips each line and drops blank
    lines before sending (checked by capturing its request body). Do the same,
    so both arms of the comparison send byte-identical prompts."""
    return "\n".join(line.strip() for line in prompt.splitlines() if line.strip())


def call_api(prompt, options, context):
    prompt = as_promptfoo_sends(prompt)
    cfg = (options or {}).get("config", {})
    with open(os.path.join(ROOT, cfg.get("schema", "schemas/ticket_format.json"))) as f:
        output_format = json.load(f)
    try:
        resp = _call_model(prompt, cfg["model"], int(cfg.get("max_tokens", 1000)), output_format)
    except Exception as e:  # report as a provider error, not a model answer
        return {"error": str(e)}

    text = "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text")
    usage = resp.get("usage", {})
    token_usage = {
        "prompt": usage.get("input_tokens", 0),
        "completion": usage.get("output_tokens", 0),
        "total": usage.get("input_tokens", 0) + usage.get("output_tokens", 0),
    }
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        # Unparseable reply: nothing can be sent. Pass the text through for the grader.
        return {"output": text, "tokenUsage": token_usage,
                "metadata": {"raw_ticket": None, "validator_problems": ["unparseable"], "rejected": True}}

    instruction = (context or {}).get("vars", {}).get("instruction", "")
    if cfg.get("validate", True):
        final, problems = validate(raw, instruction)
    else:
        final, problems = raw, []
    return {
        "output": final,
        "tokenUsage": token_usage,
        "metadata": {"raw_ticket": raw, "validator_problems": problems, "rejected": bool(problems)},
    }

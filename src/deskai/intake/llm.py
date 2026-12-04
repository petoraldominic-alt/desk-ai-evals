"""Model call for order intake.

Sends the same request as promptfoo's built-in Anthropic provider (checked by
capturing its request body in Run 5): the prompt with each line stripped and
blank lines dropped, the model, max_tokens and the structured-output schema.
Used by the eval provider (evals/intake/providers/validated.py) and the CLI.
"""
import json
import os
import time
import urllib.error
import urllib.request

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
PROMPT_PATH = os.path.join(PACKAGE_DIR, "prompts", "order_parser.txt")
SCHEMA_PATH = os.path.join(PACKAGE_DIR, "schemas", "ticket_format.json")
MODELS = {"sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5"}

API_URL = "https://api.anthropic.com/v1/messages"


def call_model(prompt, model, max_tokens, output_format):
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




def render_prompt(instruction, prompt_path=PROMPT_PATH):
    """The prompt template filled in with the PM's instruction, as promptfoo renders it."""
    with open(prompt_path) as f:
        return f.read().replace("{{instruction}}", instruction)


def load_schema(schema_path=SCHEMA_PATH):
    with open(schema_path) as f:
        return json.load(f)


def parse_ticket(resp):
    """Return (ticket or None, raw text, token usage) from an API response."""
    text = "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text")
    usage = resp.get("usage", {})
    token_usage = {
        "prompt": usage.get("input_tokens", 0),
        "completion": usage.get("output_tokens", 0),
        "total": usage.get("input_tokens", 0) + usage.get("output_tokens", 0),
    }
    try:
        return json.loads(text), text, token_usage
    except json.JSONDecodeError:
        return None, text, token_usage

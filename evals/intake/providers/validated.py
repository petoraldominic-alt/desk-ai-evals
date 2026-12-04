"""promptfoo provider: Claude + a deterministic validator.

Sends the same request as promptfoo's built-in Anthropic provider (same rendered
prompt, model, max_tokens and structured-output schema; see deskai.intake.llm),
then passes the model's ticket through a validator. Only the validated ticket is
returned as the output. The model's raw ticket and the validator's verdict go in
metadata, so each call can be scored with and without the validator.

Config (promptfooconfig.validator.yaml, frozen/configs/run5.yaml, run6.yaml):
    model:      Anthropic model id, e.g. claude-sonnet-5-5
    max_tokens: default 1000
    schema:     path to the output_format file, relative to evals/intake/
    validate:   default true; false returns the raw ticket (for debugging)
    validator:  path to the validator file, relative to evals/intake/
                (default: the package's live validator; frozen runs use
                frozen/validators/...)
"""
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                       # evals/intake
REPO = os.path.dirname(os.path.dirname(ROOT))      # repo root
sys.path.insert(0, os.path.join(REPO, "src"))      # works without `pip install -e .`
from deskai.intake.llm import as_promptfoo_sends, call_model, parse_ticket  # noqa: E402

DEFAULT_VALIDATOR = "../../src/deskai/intake/validator.py"
DEFAULT_SCHEMA = "../../src/deskai/intake/schemas/ticket_format.json"


def _load_validate(path):
    """Load validate() from a validator file (relative to evals/intake/), so a
    frozen run config can use the exact validator version that run used."""
    full = os.path.normpath(os.path.join(ROOT, path))
    spec = importlib.util.spec_from_file_location(f"validator_{abs(hash(full))}", full)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.validate


def call_api(prompt, options, context):
    prompt = as_promptfoo_sends(prompt)
    cfg = (options or {}).get("config", {})
    with open(os.path.join(ROOT, cfg.get("schema", DEFAULT_SCHEMA))) as f:
        output_format = json.load(f)
    try:
        resp = call_model(prompt, cfg["model"], int(cfg.get("max_tokens", 1000)), output_format)
    except Exception as e:  # report as a provider error, not a model answer
        return {"error": str(e)}

    raw, text, token_usage = parse_ticket(resp)
    if raw is None:
        # Unparseable reply: nothing can be sent. Pass the text through for the grader.
        return {"output": text, "tokenUsage": token_usage,
                "metadata": {"raw_ticket": None, "validator_problems": ["unparseable"], "rejected": True}}

    instruction = (context or {}).get("vars", {}).get("instruction", "")
    if cfg.get("validate", True):
        final, problems = _load_validate(cfg.get("validator", DEFAULT_VALIDATOR))(raw, instruction)
    else:
        final, problems = raw, []
    return {
        "output": final,
        "tokenUsage": token_usage,
        "metadata": {"raw_ticket": raw, "validator_problems": problems, "rejected": bool(problems)},
    }

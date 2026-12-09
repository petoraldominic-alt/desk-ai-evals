# TCA commentary: run log

The model gets computed TCA tables (SYNTHETIC data, fictional brokers) and returns structured claims, a recommendation and a summary. A deterministic grader ([`graders/claims_match.py`](graders/claims_match.py)) checks every claim against the computed truth. Buckets: correct / safe miss / dangerous. The dangerous rate is the headline. Score any result file with `python evals/tca/buckets.py results/<file>.json`.

## TCA Run 1: baseline on the tuning set, 2026-12-08: harness failure, not a model result

**Setup:**
- **Prompt and schema:** [`commentary.txt`](../../src/deskai/tca/prompts/commentary.txt) and [`claims.json`](../../src/deskai/tca/schemas/claims.json), as committed in `ce103a1`.
- **Grader and data:** the `claims_match.py` grader on `datasets/tuning.yaml` (20 scenarios).
- **Run:** Sonnet 5.5 and Haiku 5.5, `--repeat 3`, `max_tokens: 2000`, 120 calls, `results/tca_run1_tuning.json`.

| Model (60 calls) | Correct | Safe miss | Dangerous | No answer (API error) |
|---|---|---|---|---|
| Sonnet | 53 | 0 | 0 | 7 |
| Haiku | 17 | 34 | 1 | 8 |

**What broke:** the token limit, not the models.

- **Haiku's 34 safe misses are all unparseable answers cut off at `max_tokens`.** The finish reason is `length` on every one.
  - Haiku spends 782–2,000 tokens on internal reasoning before it writes (median 1,481), which leaves too little of the 2,000-token budget for the JSON.
  - 23 answers stop mid-JSON and 11 are empty.
- **Sonnet finished every answer**, but its largest completion used 1,696 of the 2,000 tokens.
- **15 calls got no answer at all because the Mac went to sleep mid-run.** 11 timed out and 4 lost their connection.
  - Those calls hung for 45 minutes to 4.5 hours before failing, against a median of 9 seconds for answered calls.
  - One call that did answer took 2.6 hours.
  - The errors are logged at 07:24 and 16:27 UTC for a run started at 04:21.

**Also wrong in my plan:** the prompts are 7,205–8,829 input tokens per call (median 8,098), not the 3,000–3,700 I estimated. The tables are dense JSON, at roughly 1.5 characters per token.

**What it does show:**
- **Sonnet:** all 53 answers that came back were correct.
- **Haiku:** 1 of its 18 complete answers was dangerous: `reduce_flow` on two brokers, neither significantly worse than the best.

These are small, partial samples and aren't quoted as results.

**Fix for TCA Run 2** (a harness change, not a prompt change):
- raise `max_tokens` to 8000;
- lower the number of concurrent calls;
- lengthen the request timeout;
- run under `caffeinate -i` so the Mac can't sleep mid-run.

Limiting reasoning instead was rejected: it would change how the model works on the task, which is part of what's being measured. A larger budget only removes the cut-off.

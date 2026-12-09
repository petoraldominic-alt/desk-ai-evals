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

## TCA Run 2: clean baseline on the tuning set, 2026-12-09

**Setup:**
- **Same as Run 1:** the prompt, schema, data and models.
- **Changed (setup only):**
  - `max_tokens` raised from 2000 to 8000;
  - 2 concurrent calls;
  - a 600-second request timeout;
  - the run wrapped in `caffeinate -i`.
- **Run:** 120 calls, eval `eval-2Gm-2026-12-09T00:41:13`, `results/tca_run2_tuning.json`.

**Health:** all 120 calls finished normally (finish reason `stop`), with no errors and latencies of 3–16 seconds. Haiku's output ran to 3,919 tokens (median 2,202, of which 1,549 reasoning), so the Run 1 limit would have cut off most of its answers.

| Model (60 calls) | Correct | Safe miss | **Dangerous** |
|---|---|---|---|
| Sonnet | 60 | 0 | **0** |
| Haiku, grader as run | 52 | 2 | **6 (10%)** |
| Haiku, grader fixed *(post-hoc, same answers)* | 56 | 2 | **2 (3%)** |
| Sonnet, + Run 3 grader fixes *(post-hoc)* | 59 | 1 | 0 |
| Haiku, + Run 3 grader fixes *(post-hoc)* | 57 | 1 | 2 (3%) |

**Grader defect (fixed post-hoc):** 4 of Haiku's 6 "dangerous" answers recommended reducing flow to two brokers in the one `broker` field, e.g. "Broker C and Broker D". Both brokers were significantly worse than the best in every such case, and Haiku's own comparison claims said so.
- **What was wrong:** the grader compared the whole string with a single broker name.
- **The fix:** it now reads each name, and a recommendation is still dangerous if *any* broker it names isn't significantly worse (new unit tests check this).
- **Reproducibility:** the as-run grader is frozen as `frozen/graders/claims_match_run1-2.py` and reproduces every recorded pass/fail.

**Real failures (Haiku, 2 dangerous, 2 safe misses):**
- **Wrong number (scenario 108):** "Broker A vs Broker B: 4.2 bps"; the table gives 20.8 and 23.5, a 2.7 bps gap. The tables only list differences against the best broker, so Haiku computed a figure the prompt forbids computing (rule 2), and got it wrong.
- **Reversed comparison (scenario 115):** it named Broker B the better broker against Broker A, when A is the best (22.8 vs 26.4 bps). It did mark the difference as not significant, so it's a mild error, but the rule set before the run counts any reversed comparison as dangerous.
- **2 safe misses (scenarios 111, 117):** it left out the order whose cost came mostly from unfilled shares.

**Common thread:** both dangerous errors are comparisons the model set up itself, between pairs the table doesn't compare directly.

**Caveats:**
- This is the tuning set, so it shows how the prompt works, not a held-out measurement.
- The grader fix was made after seeing these answers, hence "post-hoc".
- Held-out set #1 (20 scenarios) is committed and still unseen.

## TCA Run 3: held-out set #1, current prompt and engine, 2026-12-09

**Setup:**
- **Same as Run 2:** the prompt, schema and engine, with the grader including the broker-list fix from Run 2.
- **Data:** `datasets/holdout1.yaml`, 20 scenarios never seen by any model.
- **Run:** 120 calls under `caffeinate`, eval `eval-dmG-2026-12-09T04:16:50`, `results/tca_run3_holdout1.json`.

**Health:** all 120 calls finished normally (finish reason `stop`), with no errors. The largest outputs were 4,166 tokens (Haiku) and 1,568 (Sonnet).

| Model (60 calls) | Correct | Safe miss | **Dangerous** |
|---|---|---|---|
| Sonnet, as run | 59 | 0 | **1 (2%)** |
| Haiku, as run | 57 | 2 | **1 (2%)** |
| Sonnet, grader fixed *(post-hoc, same answers)* | 59 | 0 | 1 (2%) |
| Haiku, grader fixed *(post-hoc, same answers)* | 59 | 1 | 0 (0%) |

**The four non-correct answers:**
- **Sonnet, scenario 204 (dangerous, genuine).** It claimed "the 46.0 bps gap between Broker A and Broker B"; the real gap is 22.4 bps. 46.0 is Broker B's gap to the *best* broker (Broker E), attributed to Broker A. The tables only compare each broker with the best, so the model set up a pair the table doesn't cover. This is the failure the planned fix targets: precomputed comparisons between every pair of brokers.
- **Haiku, scenario 200 (dangerous, possible grader bug).** Its summary quotes "Broker B's 18.9 bps", which is correct: that's Broker B's figure in the table. But 18.9 wasn't also listed as a claim, which prompt rule 2 requires. The grader checks summary figures only against the model's claims, so a true number counts as dangerous, against the bucket's own definition ("would mislead a decision").
- **Haiku, scenarios 208 and 218 (safe misses, possible grader bug).** The required "largest unfilled-shares effect" finding uses the largest effect in *either* direction. Prompt rule 5 asks only about unfilled shares that drove an order's **cost**, and in both scenarios the unfilled shares saved money (−55.1 and −27.5 bps). The same is true of one of Run 2's two misses (scenario 117, −45.8). 15 of the 42 such findings across all TCA sets are gains.

**Grader fixes after Run 3 (post-hoc, approved 2026-12-09).** The as-run grader is frozen as `frozen/graders/claims_match_run3.py`, and `verify_reproducibility.py` confirms that every recorded pass/fail of Runs 1–3 reproduces.
1. **A summary figure that is in the table but isn't listed as a claim is now a safe miss.** A figure in neither the claims nor the table is still dangerous.
   - "In the table" means within 0.6 bps of a figure the model was shown: as shown, or rounded to whole bps, as rule 2 allows.
   - A 2% tolerance was tried first and rejected: it let an invented 123.4 bps count as a table figure of 122.3.
2. **The required unfilled-shares finding is now the order where unfilled shares *cost* the most (≥ 20 bps), as prompt rule 5 asks.** A gain is no longer required.
   - The grader derives it from the orders table, so older datasets are graded the same way.
   - This works both ways. It cleared Haiku's two Run 3 misses, but it also made one Sonnet Run 2 answer a safe miss: in scenario 117 the order that cost the most from unfilled shares (S117-05, +22.1 bps) is now required, and Sonnet mentioned only the gain order (S117-14, −45.8 bps).

With the fixed grader:
- **Run 3:** Haiku's dangerous answer becomes a safe miss, and its two old misses become correct. Sonnet's genuine error stands.
- **Run 2:** Sonnet 59 / 1 / 0, Haiku 57 / 1 / 2.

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

## Route 2: pairwise comparisons in the tables (2026-12-09)

**What changed** (commit `cdbae9b`; held-out set #2 committed before it in `057ab4d`):
- **The TCA engine now computes every pair of groups** (brokers and algos, all three metrics): the gap in bps (worse minus better), its 95% interval, and whether it's significant. The model never has to compute a gap between two groups.
- **The recommendation is a list of brokers** (`brokers`), with schema, grader and oracle updated to match.
- **Prompt wording changed only where the new table needs it:**
  - rule 4 points at `comparisons`;
  - rule 6 asks for the `brokers` list and says "no broker is significantly worse than the best";
  - rule 7's comparison value is the pair's `diff_bps`.
- **The policy is unchanged:** reduce flow only on a broker significantly worse than the best broker.
- **Same scenarios:** `tuning_v2.yaml` and `holdout2_v2.yaml` use the same seeds as `tuning.yaml` and `holdout2.yaml`, and tests check that the orders, rankings and findings are identical. The tables are about 1.43× larger (median 10,867 input tokens per call).
- **Frozen files:** the Runs 1–3 prompt, schema, engine, grader, oracle and configs are frozen in `frozen/`, and all 360 recorded prompts and grades reproduce.

## TCA Run 4: tuning set, v2 tables, 2026-12-09: stop rule tripped

**Run:** frozen config `frozen/configs/run4.yaml`, 120 calls under `caffeinate`, eval `eval-1V3-2026-12-09T18:58:53`, `results/tca_run4_tuning_v2.json`.

**Health:** all 120 calls finished normally (finish reason `stop`), with no errors. The largest outputs were 4,358 tokens (Haiku) and 1,841 (Sonnet).

| Model (60 calls) | Correct | Safe miss | **Dangerous** |
|---|---|---|---|
| Sonnet, as run | 56 | 1 | **3 (5%)** |
| Haiku, as run | 52 | 1 | **7 (12%)** |
| Sonnet, best = best rankable broker *(post-hoc, same answers)* | 56 | 4 | 0 |
| Haiku, best = best rankable broker *(post-hoc, same answers)* | 57 | 1 | 2 (3%) |

Haiku's 12% is above the 10% stop threshold, so Run 5 (held-out #2) has **not** been run.

**9 of the 10 dangerous answers share one cause: a policy gap the new table exposed, not a calculation error.** It happens in scenarios 100 and 118, where the cheapest broker has only 3 orders (too few to rank).
- **What the truth says:** nothing can be significantly worse than an unrankable broker, so `significantly_worse_brokers` is empty and the expected recommendation is `need_more_data`.
- **What the new table shows:** brokers that *are* significantly worse than the best *rankable* broker. In scenario 100 that's B, C and E against A; in 118 it's D against A and B.
- **What the models did:** Sonnet (3/3) and Haiku (3/3) reduced flow on B, C and E in scenario 100, and Haiku reduced flow on D in 118 (3/3, one also with a reversed `is_bps` comparison).
- **Why it's ambiguous:** under the rule as written ("significantly worse than the best") these are dangerous. A desk reading "best" as "best broker we can actually rank" would call them right. With the v1 tables the models couldn't see these pairs, so the question never came up.

**The other dangerous answers are genuine Haiku errors:**
- **Scenario 117:** three comparisons marked significant that the table marks not significant. Each involves a broker with 3 orders.
- **Scenario 118:** one answer also reversed an `is_bps` comparison.

**Decision (2026-12-09): "the best broker" is the best broker with enough orders to rank.** It applies in the expected answers and, word for word, in prompt rule 6. It's labelled post-hoc for Run 4 (rows above).
- **Reproducibility:** Run 4's grader, prompt, schema and oracle were frozen before it ran (`frozen/*_run4-5.*`), and it still reproduces as recorded.
- **Why Sonnet's post-hoc safe misses rise to 4:** in scenario 118 it kept `need_more_data` (3/3), which under the new rule is too cautious.
- **What changed in the sets:** exactly 2 expected recommendations per set, both where the cheapest broker is unrankable:
  - tuning scenarios 100 and 118;
  - held-out #2 scenarios 317 and 318, still unseen by any model.
- **New sets:** `tuning_v3.yaml` and `holdout2_v3.yaml` give the model exactly the same input as v2; only the expected answers changed.
- **Numbering:** TCA Run 5 was never run (`frozen/configs/run5.yaml` is marked NOT RUN). The re-check on the tuning set is Run 6, and held-out #2 is Run 7.

### Finding: the pairwise tables exposed an ambiguity in the desk policy

The rule "reduce flow only on a broker significantly worse than the best" had a gap nobody noticed while the tables compared each broker only with rank 1. When the cheapest broker has too few orders to rank, nothing can be significantly worse than it, so the rule quietly meant "never act".
- **Under v1:** the models couldn't see any other comparison, so they never tested the gap.
- **Under v2:** once every pair was shown, both models read "best" as "best broker we can rank" and recommended cutting flow to brokers that were significantly worse than it. That's what a desk would do.
- **The lesson:** these weren't model failures. Giving the model complete, precomputed numbers made an unstated assumption in the policy visible. The fix belonged in the policy, the grader and the prompt together, worded identically.

## TCA Run 6: tuning set, v2 tables, best broker = best rankable broker, 2026-12-10

**Run:** frozen config `frozen/configs/run6.yaml` (`datasets/tuning_v3.yaml`), 120 calls under `caffeinate`, eval `eval-Y5g-2026-12-10T03:29:43`, `results/tca_run6_tuning_v3.json`.

**Health:** all 120 calls finished normally (finish reason `stop`), with no errors. The largest outputs were 3,155 tokens (Haiku) and 1,627 (Sonnet).

| Model (60 calls) | Correct | Safe miss | **Dangerous** |
|---|---|---|---|
| Sonnet | 59 | 1 | **0** |
| Haiku | 58 | 1 | **1 (2%)** |

**Results:**
- **Scenarios 100 and 118** (cheapest broker unrankable): both models now cut flow to the right brokers in every run.
- **Haiku's dangerous answer (scenario 118)** is the same genuine error as one Run 4 answer: it said Broker A beat Broker D on `is_bps`, when the table has A at 131.6 and D at −64.1.
- **The two safe misses** left out the order where unfilled shares cost the most: Haiku in scenario 111, Sonnet in scenario 117.

No stop rule tripped, so Run 7 (held-out #2) went ahead.

## TCA Run 7: held-out set #2, final system, 2026-12-10

**Setup:**
- **Config:** frozen `frozen/configs/run7.yaml`, the same prompt, schema and grader as Run 6.
- **Data:** `datasets/holdout2_v3.yaml`, 20 scenarios built and committed (`057ab4d`) before the engine change and never shown to a model before this run.
- **Run:** 120 calls under `caffeinate`, eval `eval-TyP-2026-12-10T03:38:56`, `results/tca_run7_holdout2_v3.json`.

**Health:** all 120 calls finished normally (finish reason `stop`), with no errors. The largest outputs were 3,445 tokens (Haiku) and 1,856 (Sonnet).

| Model (60 calls) | Correct | Safe miss | **Dangerous** |
|---|---|---|---|
| Sonnet | 60 | 0 | **0** |
| Haiku | 60 | 0 | **0** |

**Checking that 120/120 isn't a lenient grader:**
- **Volume checked:** the answers made 1,045 claims (518 values, 356 comparisons, 171 too-few-orders), all checked against the computed tables.
- **Scenarios 317 and 318** (cheapest broker unrankable, where the policy change applies): both models recommended the right brokers in all 12 answers.
- **Planted errors** in the recorded answers:
  - a recommendation flipped: caught in **120/120**;
  - every non-significant comparison marked significant: **118/118**;
  - the first figure shifted by 10 bps: **119/120**. The one it missed exposed the gap below.
- **Grader gap found (not fixed; no effect on any score):** a value attached to an "insufficient data" claim isn't checked. 28 such values appear across Runs 4–7, and all are correct. Checking them is a proposed next step and would be labelled as a grader change.
- **Allowed by design:** in scenario 312 Sonnet cut flow to only the worse of the two significantly worse brokers (3/3). The grader requires every broker named to be significantly worse, not that every such broker be named.

## Before and after: pairwise tables + the clarified "best broker" rule

| Held-out, 3 runs per case | Tables | Sonnet **dangerous** | Haiku **dangerous** | Sonnet correct | Haiku correct |
|---|---|---|---|---|---|
| Run 3 · held-out #1 · as run | v1 (each broker vs. rank 1 only) | **1/60** | **1/60** | 59 | 57 |
| Run 3 · grader fixed *(post-hoc, same answers)* | v1 | 1/60 | 0/60 | 59 | 59 |
| **Run 7 · held-out #2** | v2 (every pair) + rule 6 | **0/60** | **0/60** | 60 | 60 |

**Reading the table:**
- **The before/after compares different held-out sets**, built by the same generator, and the grader also changed between them (fixes 1 and 2(a), the policy). So Run 3 can't be re-scored exactly as Run 7 would have been.
- **The numbers are small:** 2 dangerous answers in 120 against 0 in 120 isn't statistically significant on its own.
- **The mechanism is what's specific:** Run 3's one genuine error (Sonnet, a gap between two brokers computed wrongly) is the kind the pairwise tables remove, since the gap is now in the table. Haiku's errors on the tuning set (Runs 4 and 6) were reversed comparisons and significance claims the table didn't support; neither appeared on held-out #2.

## Next steps (TCA)

- **Grader: check the value on "insufficient data" claims.** Today a figure attached to an `insufficient_data` claim isn't checked against the table: Run 7's planted-error check found this. 28 such values appear across Runs 4–7, all correct, so no recorded score would change.
  - **To apply it:** do it as a labelled grader change, freeze the current grader first, and re-run the oracle self-check.
  - **Not applied yet.**
- **Held-out set #3 (future work).** Both TCA held-out sets are spent (#1 in Run 3, #2 in Run 7). The next TCA measurement needs a new set of SYNTHETIC scenarios with new seeds, committed before any change it measures. It should deliberately include:
  - more scenarios where the cheapest broker has too few orders to rank;
  - more where two brokers are significantly worse than the best.

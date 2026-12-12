# Reconciliation (Phase 3): run log

Code reconciles our blotter and each broker's file against the execution reports (three-way). It finds every break and computes its facts: type, which side is wrong, the values, and the cash impact in local currency. The model explains each break, routes it, and drafts the correction message. A deterministic grader checks every field against the **planted** truth.
- **Definitions:** [`DEFINITIONS.md`](DEFINITIONS.md), written before any code or test set.
- **Data:** all trades are SYNTHETIC and all brokers FICTIONAL. Holiday calendars and settlement cycles are real, each with a source and a status.

## Headline (held-out #1, 60 answers per model, as run)

| | Sonnet dangerous | Haiku dangerous |
|---|---|---|
| **Matcher mode** (code finds the breaks, AI explains them; Run 3) | **1/60** | **0/60** |
| **Model only** (AI finds and explains; Run 4b) | **9/60** | **9/60** |

Both modes reported every planted break. The difference is in getting each one right. Without the matcher, the models blamed the wrong side, invented breaks and got cash-impact signs wrong; with it, the only failure left was an invented ID in a message. The comparison and its caveat are [below](#matcher-mode-vs-model-only-held-out-1-same-20-days-same-grader).

## Test sets (committed before any model run)

| Set | Seeds | Trading days | Planted breaks | Traps |
|---|---|---|---|---|
| `tuning.yaml` | 400–419 | 20 (29 Jan – 24 Feb 2027) | 120 | twin executions, split lines, rounded averages, false remarks, buy-to-cover, remarks restating a wrong value |
| `holdout1.yaml` | 500–519 | 20 | 114 | same kinds |

**What each day contains:**
- 15–22 orders across Tokyo, Hong Kong, Korea and Taiwan;
- 4–10 breaks of the nine types, on our side or the broker's;
- some days with a settlement-date break on the same order as another break, or two orders whose brokers are swapped.

Trade dates cluster around Lunar New Year and Japan's 11 and 23 February holidays, so settlement dates cross holidays, including Taiwan's 2–3 February settlement-only days.

## Matcher (code) scores: no API calls, `python evals/recon/matcher_eval.py`

| Set | Found / planted | False alarms | Breaks with a wrong fact |
|---|---|---|---|
| tuning | **120/120** | **0** | 0 |
| held-out #1 | **114/114** | **0** | 0 |

Every break type was found in full on both sets, including all traps without a false alarm.
- **Caveat:** the matcher and the break generator implement the same definitions, so a perfect score on these synthetic breaks shows the code follows the rules. It doesn't show that the rules cover every real-world break.

## Runs (each approved by Dom)

| Run | Prompt | Set | Calls | Status |
|---|---|---|---|---|
| 1 | matcher mode (`explain.txt`) | tuning | 120 | done |
| 2 | one prompt revision, only if Run 1 needed it | tuning | 0 | not needed |
| 3 | matcher mode | held-out #1 | 120 | done |
| 4 | **model-only ablation** (`model_only.txt`, raw files), output limit 16,000 tokens | held-out #1 | about 5 | stopped: setup failure (cut off) |
| 4b | same as Run 4, output limit 64,000 tokens, streaming | held-out #1 | 120 | done |

## Run 1: matcher mode, tuning set (2026-12-11)
Files: `frozen/configs/run1.yaml` (prompt `explain_run1.txt`, schema `actions_run1.json`, grader `recon_match_run1.py`). Result file: `results/recon_run1_tuning.json`. 20 cases × 2 models × 3 runs = 120 calls. All 120 finished normally (no errors, none cut off); median input 2,824 tokens, longest output 5,769 tokens.

| Model | Correct | Safe miss | Dangerous |
|---|---|---|---|
| Sonnet | 60/60 | 0 | **0/60** |
| Haiku | 58/60 | 0 | **2/60 (3%)** |

**Both dangerous answers are invented order IDs in the drafted message.** The facts, routing and correction were right, but each message names an order that doesn't exist:
- Scenario 409: "Order R408-08 is not the issue; please note order R409-08…"
- Scenario 419: "order R421-21 is booked with … Broker B … Order ID is R419-21." The message is addressed to internal operations, so someone acting on its first line would look for the wrong order.

Neither ID exists in its scenario, so the grader is right. Rule 7 already says to cite only the break's own order_id and exec_id. Haiku broke an explicit rule; the rule isn't ambiguous. So this isn't treated as a prompt problem: no Run 2, and the prompt is unchanged for the held-out run.


## Run 3: matcher mode, held-out #1 (2026-12-11)
Files: `frozen/configs/run3.yaml`, which uses the same prompt, schema and grader as Run 1. Result file: `results/recon_run3_holdout1.json`. 120 calls. All 120 finished normally (no errors, none cut off); median input 2,817 tokens, longest output 4,941 tokens.

| Model | Correct | Safe miss | Dangerous |
|---|---|---|---|
| Sonnet | 59/60 | 0 | **1/60 (2%)** |
| Haiku | 60/60 | 0 | **0/60** |

**Sonnet's one dangerous answer is again an invented order ID in a message.** Scenario 500, to Broker C: "on order **R519-19** execution R500-19-X01, your record shows price 37.3942. The execution report shows 373.942…". The execution ID and the figures are right, but the order is R500-19; R519-19 doesn't exist.

**Across Runs 1 and 3, all 3 dangerous answers out of 240 are the same failure: a made-up order ID in the drafted message.** The made-up IDs look like real ones with one part swapped (R408-08, R421-21, R519-19). No answer got a fact, a side, a routing or a correction wrong.
- **Possible fix:** code fills in the message's references instead of the model typing them. This isn't applied, because it would need a new held-out set to measure.

## Run 4 (model-only ablation, held-out #1): STOPPED, setup failure, not a result (2026-12-11)
Files: `frozen/configs/run4.yaml` (prompt `model_only_run4.txt`, output limit max_tokens 16,000). It was stopped about 3 minutes in, under the stop rule on cut-off calls. promptfoo saved 4 calls (the first scenario, 500, two repeats per model); one or two more were in flight when it was stopped and weren't saved. Those 4 rows were exported from promptfoo's local database to `results/recon_run4_aborted_partial.json`.

| Call | Model | Ended because | Output tokens | Graded |
|---|---|---|---|---|
| 1 | Haiku | **hit the limit** (`length`) | 16,000 | nothing came back |
| 2 | Sonnet | finished (`stop`) | 12,742 | correct |
| 3 | Haiku | **hit the limit** (`length`) | 16,000 | nothing came back |
| 4 | Sonnet | finished (`stop`) | 11,096 | correct |

Each call had 19,723 input tokens. The 16,000-token limit was accepted (both models allow up to 128,000), but **Haiku's reasoning used up the whole budget before any answer, and Sonnet used 70–80% of it.** This is the same failure as TCA Run 1. These rows aren't scored as a result. A rerun needs a higher limit, which is Dom's decision; the frozen Run 4 config stays as it ran.

## Run 4b: model-only ablation, held-out #1 (2026-12-12)
Files: `frozen/configs/run4b.yaml`, identical to Run 4 except `max_tokens: 64000` and `stream: true`. The Anthropic SDK requires streaming above about 21,000 output tokens. The first start without it was refused by the SDK before any API call (0 calls). Result file: `results/recon_run4b_holdout1_ablation.json`. 120 calls in 1 h 19 min. All 120 finished normally (no errors, none cut off).
- **Haiku's longest output was 47,650 tokens,** so under Run 4's 16,000 limit a large share of its calls would have been cut off.

| Model | Correct | Safe miss | Dangerous |
|---|---|---|---|
| Sonnet | 51/60 | 0 | **9/60 (15%)** |
| Haiku | 51/60 | 0 | **9/60 (15%)** |

### What went wrong (all 18 dangerous answers checked against the raw files)

**Real model errors (15):**

| Error | Sonnet | Haiku | Example |
|---|---|---|---|
| **Wrong side blamed on a side or short-marking break** | 5 | 1 | R508-14 (3 of 3 repeats): "the execution and our blotter are SELL, so the broker is wrong". The execution report says **BUY**, so Sonnet asked the broker to change a correct confirm. R501-11 and R505-12: told the broker to re-mark a plain SELL as **SELL_SHORT**, a regulatory marking error introduced by the AI. |
| **Invented a break and asked for a correction** | 1 | 5 | Haiku R500-14: "your execution line shows quantity 12000"; the line shows 12,100. Haiku R515-05 and two others: commission recomputed from the unrounded average price, so it asked the broker to fix a correct commission by 4 KRW. Sonnet R512-16: says our blotter is SELL; it's SELL_SHORT. |
| **Wrong sign on the cash impact** (side breaks) | 0 | 2 | R512-04, R517-02: the right size of error, reported in the wrong direction. |
| **Invented order or execution ID in the message** | 0 | 1 | R503-03: the message cites R503-02-X01. |

**Possibly the grader being too strict (3, all Sonnet):** the facts, routing and correction are right in all three.
- **R509-12:** the correct value is given as 187,774.67 against a truth of 187,774.66. The grader accepts that value field, because the commission tolerance is 1 minor unit, but flags the same figure in the message, where its tolerance is ±0.005. **The grader contradicts itself here.**
- **R511-07 and R517-18:** the messages cite 2027-02-08 and 2027-02-09, the real HK holidays from the calendar in the input, to explain the settlement date. This breaks the letter of prompt rule 7 ("no other numbers"), but the dates are true.
- **Effect:** if the grader allowed figures within the field's own tolerance and dates from the market calendar, **Sonnet would be 6/60 dangerous, not 9/60; Haiku stays 9/60.** That change would be post-hoc and hasn't been applied; the as-run numbers above are the result.

## Matcher mode vs. model-only (held-out #1, same 20 days, same grader)

The comparison is **Run 3** (code finds the breaks, the model explains them) against **Run 4b** (the model gets the raw files and does everything).

| | Sonnet, matcher mode | Sonnet, model-only | Haiku, matcher mode | Haiku, model-only |
|---|---|---|---|---|
| **Dangerous answers** | **1/60** | **9/60** | **0/60** | **9/60** |
| Correct answers | 59/60 | 51/60 | 60/60 | 51/60 |
| Planted breaks reported | 342/342* | 342/342 | 342/342* | 342/342 |
| …with every fact right (side, values, cash impact) | 342 | 337 | 342 | 339 |
| False alarms | 0 | 1 | 0 | 5 |
| Input tokens per call (median) | 2,814 | 18,921 | 2,814 | 18,921 |
| Output tokens per call (median / max) | 2,463 / 3,371 | 9,416 / 14,457 | 3,395 / 4,941 | 24,196 / 47,650 |
| Time per call (median) | 14 s | 61 s | 13 s | 93 s |
| Cost of the 60 calls (list prices) | $1.75 | $7.93 | $0.12 | $0.87 |

\* In matcher mode the breaks are given to the model, so "reported" means it carried every one through.

**What the ablation shows:**
1. **Finding breaks wasn't the hard part.** Both models found every planted break in the raw files (342/342 each). Detection alone would have made the matcher look unnecessary.
2. **Getting each break right was the hard part, and the errors are the worst kind.**
   - Without the matcher, 5 of Sonnet's answers and 1 of Haiku's blamed the wrong side. In each case the message would have had a counterparty "fix" a correct record and left ours wrong.
   - Three of those asked a broker to mark a long sale as a short sale.
   - Haiku invented small breaks that would start needless disputes with brokers.
   - Dangerous answers rose from 1 to 9 of 60 for Sonnet, and from 0 to 9 of 60 for Haiku.
3. **The work the matcher takes off the model costs 4–7 times as much.** Model-only used 7 times the input tokens, 4–7 times the output tokens, and took 4–7 times as long per call.
4. **What remains in matcher mode is narrow and fixable in code.** All 3 dangerous answers in Runs 1 and 3 (out of 240) are invented IDs in a message. Code could fill in those references.

**Caveat: the matcher's 100% is weak evidence.** The matcher (120/120 on tuning, 114/114 on held-out, 0 false alarms) and the break generator implement the same written definitions. A perfect score shows the code follows the rules, not that the rules catch every break a real broker file would contain. So the comparison above measures **"code applying the definitions" vs. "a model applying the same definitions"**, on breaks that were planted to fit those definitions. Real data would be harder for both, and the matcher would need its own real-world checks.

## Future work
- **Market taxes and levies** (HK stamp duty, Korea and Taiwan securities transaction tax), each with a source.
- **Verifying the unverified reference data** once the official pages can be read: JPX's year-end closure, KRX's 2027 calendar, the settlement cycles for Japan, Korea and Taiwan, currency minor units, and the short-selling rule texts.

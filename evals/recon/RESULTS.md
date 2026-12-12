# Reconciliation (Phase 3): run log

Code reconciles our blotter and each broker's file against the execution reports (three-way). It finds every break and computes its facts: type, which side is wrong, the values, and the cash impact in local currency. The model explains each break, routes it, and drafts the correction message. A deterministic grader checks every field against the **planted** truth.
- **Definitions:** [`DEFINITIONS.md`](DEFINITIONS.md), written before any code or test set.
- **Data:** all trades are SYNTHETIC and all brokers FICTIONAL. Holiday calendars and settlement cycles are real, each with a source and a status.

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

## Planned model runs (each needs approval)

| Run | Prompt | Set | Calls | Input per call |
|---|---|---|---|---|
| 1 | matcher mode (`explain.txt`) | tuning | 120 | ~2,700 tokens |
| 2 | one prompt revision, only if Run 1 needs it | tuning | 120 | ~2,700 |
| 3 | matcher mode | held-out #1 | 120 | ~2,700 |
| 4 | **model-only ablation** (`model_only.txt`, raw files) | held-out #1 | 120 | ~20,000–28,000 |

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

## Future work
- **Market taxes and levies** (HK stamp duty, Korea and Taiwan securities transaction tax), each with a source.
- **Verifying the unverified reference data** once the official pages can be read: JPX's year-end closure, KRX's 2027 calendar, the settlement cycles for Japan, Korea and Taiwan, currency minor units, and the short-selling rule texts.

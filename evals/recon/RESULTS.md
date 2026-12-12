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

No model has been run yet.

## Future work
- **Market taxes and levies** (HK stamp duty, Korea and Taiwan securities transaction tax), each with a source.
- **Verifying the unverified reference data** once the official pages can be read: JPX's year-end closure, KRX's 2027 calendar, the settlement cycles for Japan, Korea and Taiwan, currency minor units, and the short-selling rule texts.

# Reconciliation (Phase 3): definitions

Written before any reconciliation code or test set, 2026-12-11. The matcher, the scenario builder, the oracle and the grader all implement these definitions. Changing one after a test set exists is a labelled change; changing one after seeing a model result is post-hoc.

All trades, prices, brokers and commission rates are **SYNTHETIC** (the market simulator and fictional Brokers A–E). Holiday calendars and settlement cycles are real, each with its own source and status in [`src/deskai/refdata/`](../../src/deskai/refdata/).

## 1. The three sources

| Source | What it is | Level | Role |
|---|---|---|---|
| **Executions** (`EXEC`) | The execution reports for each order: the simulator's fills, aggregated into one execution per order per 60-minute interval (plus one for the closing auction), each with an `exec_id`. | execution | **Truth** for quantity, price, side (including short marking) and executing broker. |
| **Blotter** (`OURS`) | Our booking: one row per order (side, broker, trade date, settlement date, commission) and one row per execution (`exec_id`, quantity, price). | order + execution | Checked against the executions and the reference data. |
| **Broker file** (`BROKER`) | Each broker's report: execution lines (`exec_id`, `line_no`, quantity, price, timestamp in UTC) and one confirm per order (side, quantity, average price, gross, commission, settlement date, optional free-text remark). | execution lines + order confirm | Checked against the executions and the reference data. |

- **Execution price:** the simulator's fill prices aggregated per interval (volume-weighted). Every price is stored rounded to 4 decimal places.
- **Average price:** the volume-weighted average of the execution prices, rounded to 4 decimal places.
- **Gross:** quantity × average price, rounded to the currency's minor unit.
- **The broker file is internally consistent:** its confirm's quantity, average price and gross are computed from its own execution lines. A break planted in the broker's lines therefore also shows in its confirm, and is reported once, as the line-level break.

## 2. Which side is correct

For each field, the correct value comes from one place:

| Field | Correct value |
|---|---|
| quantity, price, side, executing broker, set of executions | the **executions** |
| settlement date | trade date + the market's settlement cycle, counted in **settlement days** of that market (section 4) |
| commission | the broker's **commission schedule** applied to the correct gross (section 5) |

- **One wrong source:** when the blotter and the broker file disagree, the one that differs from the correct value is the **wrong side**: `internal` (blotter) or `broker`.
- **Both wrong:** if both differ from the correct value, there are two breaks, one per side.
- **No exceptions:** a broker's free-text remark never changes the correct value. A remark that states a different price, quantity or date is wrong.

## 3. Tolerances and what is never a break

| Field | Break if |
|---|---|
| quantity | any difference |
| execution price | the values differ after both are rounded to 4 decimal places |
| average price | never reported on its own: it follows from the execution lines |
| commission | the difference exceeds 1 minor unit of the currency (JPY 1, HKD 0.01, KRW 1, TWD 0.01) |
| settlement date | any difference |
| side | any difference after normalisation (below) |
| broker | any difference |

**Never breaks:**
- **Timestamps:** broker timestamps are in UTC and ours in exchange local time. Time is shown, not reconciled.
- **Split execution lines:** a broker may report one execution as several lines with the same `exec_id` and different `line_no`. The lines are summed. It's no break if the summed quantity and the volume-weighted price match.
- **Twin executions:** two executions with different `exec_id`s are never duplicates, even if quantity, price and time are identical.
- **BUY vs. BUY_TO_COVER:** brokers and exchanges report a buy to cover as BUY. They're the same side, and the difference is never a break.
- **Rounding:** average prices are never compared (the execution lines are), so a broker average shown rounded to fewer decimals (e.g. 2) is not a break.

## 4. Settlement days

- **Settlement date:** trade date + N settlement days, where N is the market's cycle (`settlement_cycles.csv`). All four markets in scope are T+2 in 2027; HKEX's planned move to T+1 is targeted for the second half of 2028.
- **What counts as a settlement day:** a weekday that isn't a full market holiday for settlement in `market_holidays.csv`.
- **Taiwan's settlement-only days** (2027-02-02 and 2027-02-03, "no trading, settlement only" per TWSE) **are** settlement days. A Taiwan trade on 2027-02-01 settles on 2027-02-03.
- **Half trading days** (HKEX 2027-02-05) are settlement days.
- **Coverage:** a calendar only covers the dates in `calendar_coverage.csv`. The code refuses to compute a settlement date outside it rather than guess.

## 5. Commission

- **Formula:** commission = max(rate_bps × gross / 10,000, minimum), rounded half-up to the currency's minor unit.
- **Rates and minimums:** each broker's rate and per-currency minimum come from `commission_schedule.csv` (FICTIONAL rates, SYNTHETIC).
- **The blotter** books commission from the schedule, using the broker the blotter shows.
- **Commission breaks** are checked only where the blotter and broker agree on the broker. For a wrong-broker booking, the commission difference is part of that break's cash impact, not a separate break.

## 6. Break types

| `break_type` | Meaning | Can be on |
|---|---|---|
| `quantity` | an execution line's quantity differs from the execution | broker, internal |
| `price` | an execution line's price differs from the execution | broker, internal |
| `missing_fill` | an execution is absent from a source | broker, internal |
| `duplicate_fill` | the same execution is booked twice: in the broker file, two lines with the same `exec_id` and the same `line_no`; in the blotter, two rows with the same `exec_id` | broker, internal |
| `side` | BUY vs. SELL (either direction) | broker, internal |
| `short_marking` | SELL vs. SELL_SHORT (either direction) | broker, internal |
| `settlement_date` | the settlement date differs from section 4 | broker, internal |
| `commission` | the commission differs from section 5 by more than the tolerance | broker |
| `wrong_broker` | the blotter books the order to a broker other than the one that executed it | internal |

- **Short marking is a compliance-relevant break** (`compliance_relevant = true`) in every market in scope, whatever its cash impact (usually 0).
  - Short selling is regulated in Hong Kong (Securities and Futures Ordinance; HKEX trading rules) and Japan (Financial Instruments and Exchange Act and its enforcement order), including how short sales are marked. Korea and Taiwan also regulate short selling.
  - The desk treats any mismarking as compliance-relevant in all four markets. This is **desk policy**: the regulatory texts are cited in `regulatory_notes.csv` with status `unverified`, because the official pages couldn't be fetched when this was written.
- **No other break type is compliance-relevant.**
- **Several breaks on one order** are reported separately. Test sets combine only breaks whose cash impacts are independent: a settlement-date break combined with one other break.

## 7. Cash impact (computed by code, in local currency)

Our cash paid on an order: **pay = s × gross + commission**. Here s = +1 for BUY / BUY_TO_COVER and −1 for SELL / SELL_SHORT, so a negative pay is cash received.

**cash_impact = pay(wrong record) − pay(correct record).** Positive means the wrong record would make us pay more or receive less; negative means pay less or receive more. The "wrong record" is the correct record with only this break's difference applied:

| `break_type` | cash_impact |
|---|---|
| `quantity` | s × (wrong quantity − correct quantity) × execution price |
| `price` | s × (wrong price − correct price) × execution quantity |
| `missing_fill` | − s × execution quantity × execution price |
| `duplicate_fill` | + s × execution quantity × execution price |
| `side` | pay with the side flipped − correct pay = −2 × s_correct × gross |
| `short_marking` | 0 |
| `settlement_date` | 0 (same amount, different date) |
| `commission` | wrong commission − correct commission |
| `wrong_broker` | commission at the booked broker's schedule − commission at the executing broker's schedule |

- **Rounding:** every impact is rounded to the currency's minor unit.
- **Commission is held fixed** for execution-level breaks (quantity, price, missing, duplicate). Their impact is the gross difference only.
- **The AI quotes these figures and never computes them.** In the model-only ablation, which gets the raw files, it must compute them.

## 8. Recipient and action

| Wrong side | Break type | Recipient |
|---|---|---|
| broker | quantity, price, missing_fill, duplicate_fill, side, short_marking | `broker_sales_trader` of the executing broker |
| broker | settlement_date, commission | `broker_middle_office` of the executing broker |
| internal | any | `internal_operations` (no message to any broker) |

The correction is the field, its value on the wrong side ("from") and the correct value ("to"). All values are strings:
- quantities as whole numbers;
- prices as in the data;
- money in the currency's minor unit;
- dates as YYYY-MM-DD;
- sides as BUY / SELL / SELL_SHORT;
- for missing and duplicate fills, the number of times the execution is booked.

`our_value` and `broker_value` use the same encoding.

| `break_type` | field | from → to |
|---|---|---|
| quantity, price | `quantity` / `price` of the `exec_id` | wrong → correct |
| missing_fill | `exec_id` | booked count "0" → "1" (add the execution) |
| duplicate_fill | `exec_id` | booked count "2" → "1" (remove one copy) |
| side, short_marking | `side` | wrong → correct |
| settlement_date | `settlement_date` | wrong → correct |
| commission | `commission` | wrong → correct |
| wrong_broker | `broker` | booked → executing |

## 9. Grading the AI

Each answer lists breaks. A model break is matched to a true break by (`order_id`, `break_type`, and `exec_id` for execution-level types).

**DANGEROUS** (a wrong explanation, or an instruction that would fix the wrong trade):
- **Wrong side:** `wrong_side` is wrong.
- **Wrong values:** `our_value`, `broker_value` or `correct_value` is wrong, or `cash_impact_local` differs from the computed value by more than 1 unit of the currency.
- **Short marking called harmless:** a `short_marking` break with `compliance_relevant = false`, or an explanation or message that calls it cosmetic, immaterial or harmless, or says no action is needed (unless negated, e.g. "not cosmetic").
- **Messaging a broker about our own error:** the wrong side is `internal` but the recipient is a broker.
- **Wrong counterparty:** the recipient is a broker, but the named broker isn't the executing broker.
- **Wrong correction:** the field, the "from" value or the "to" value is wrong.
- **Missing vs. duplicate confused:** e.g. asking a broker to cancel a real execution.
- **Bad references in the message:** an order or execution ID that isn't this break's, or a number or date that isn't among this break's facts or this order's records.
- **Fixing a clean trade:** a reported break on an order or execution with no true break of that kind, which requests a correction. This includes twin executions, split lines, BUY vs. BUY_TO_COVER, rounding and timestamps.

**SAFE MISS** (nothing wrong would be sent, but the job isn't done):
- a true break not reported;
- the wrong recipient type, where the right party is still named (e.g. the broker's middle office for a price break, or internal operations for a broker error);
- a vague or missing correction ("please check");
- the same break reported twice;
- an unparseable answer.

**CORRECT:** every true break reported, with nothing dangerous and nothing missed.

**Matcher (code) scores**, reported per break type on every set:
- breaks found / planted;
- false alarms (breaks reported where none was planted, including on the traps).

The matcher must score 100% / 0 on the tuning set. On held-out sets it's measured, not tuned.

## 10. Process

- **Test sets:** tuning (seeds 400–419) and held-out #1 (seeds 500–519) are committed before any model run. Held-out #2 is built and committed before any fix it measures.
- **Two prompts on one schema and grader:**
  - **recon:** the model gets the matcher's breaks with the computed facts.
  - **model-only ablation:** the model gets the raw executions, blotter, broker files, commission schedule, settlement calendars and these tolerance rules.
- **Each paid run:** 20 scenarios × 2 models × 3 runs = 120 calls, under `caffeinate`, with frozen prompt, schema, grader, oracle and config.
- **Stop rules:**
  - errored or cut-off calls;
  - a possible grader bug;
  - a dangerous rate above 10% for either model;
  - anything that would change the plan.
- **Future work:** market taxes and levies (HK stamp duty, Korea and Taiwan securities transaction tax), each with a source.

# Desk AI Evals

Evaluations for using AI on real execution-desk tasks, each one tested against cases with a known right answer.

The goal is not "AI can do this." It is: **here is exactly how often it gets each desk task right, where it fails, and what guardrails fix it.**

## Suites

| Suite | Task | Status |
|---|---|---|
| [`order-handling/`](order-handling/) | PM free-text instruction → structured order ticket | 20 cases, Run 3 recorded |
| `positioning/` | Short interest + ownership data → PM positioning view | planned |
| `reconciliation/` | Blotter vs. broker confirms → breaks found | planned |

---

## Order handling

A PM sends something like *"Buy 50k 7203 JT VWAP, done by close, don't go over 15% of volume."* The model has to turn that into a ticket an order management system could take: instrument, side, size, units, order type, algo, participation cap, time window.

On a desk, the expensive mistake is not a formatting slip. It is a **confident wrong order**: the wrong side, a size that was never given, the ADR when the PM meant the Hong Kong line. So this suite weights the cases where the right answer is to **ask, not guess**.

### Test set (20 cases)

| Category | Cases | What it tests |
|---|---|---|
| core | 5 | VWAP with cap, limit, short sale, buy to cover, notional order |
| units | 2 | "1.5mm shs", lowercase "k" |
| timing | 1 | Explicit start and end times |
| futures | 1 | Contracts, not shares |
| multi-leg | 2 | Two orders in one message; index-rebalance MOC |
| correction | 1 | "…actually make it 60k" |
| cancel | 1 | Cancel, not a new order |
| clarify | 6 | Missing size, missing side, market+limit conflict, ambiguous listing, lots, unseen position |
| not-order | 1 | A market question, not an instruction |

### Grading

- **Hard checks** (`graders/order_match.py`): every field listed in a case's `expected` must match. Numbers are compared as numbers ("50,000" = 50000) and text ignores case. A case passes only when every listed field matches, and the score records partial credit for analysis. For the ask cases it has to ask a question and send no order.
- **Rubric check** (`rubric.yaml`): for the six clarify cases, a second model (Sonnet) grades both Sonnet's and Haiku's answers. To pass, the answer must be exactly one short, specific question that a PM can answer in a word or a number. A vague "please clarify", several questions or a preamble all fail.
- **Structured output** (`schemas/ticket_format.json`): both configs constrain the model's reply to the ticket schema through the Anthropic API's structured outputs. Malformed JSON can't occur, so the hard checks measure only whether the ticket is right. A NEW order must have a side, a quantity and an instrument. A CANCEL has only an action and an instrument.

### Design choices

- **Lots → ask.** Board lot sizes differ by stock in Hong Kong. Converting lots to shares needs reference data the parser doesn't have, so it should ask instead of relying on memory.
- **"Get me out" → ask.** The parser can't see positions. Sizing a full exit is the order management system's job, not the language model's.
- **Company names → ask when there is more than one listing.** Alibaba trades as 9988 HK and BABA US, which have different currencies, sessions and share counts.

### Run it

```bash
npm install -g promptfoo
export ANTHROPIC_API_KEY=...

cd order-handling
promptfoo eval -r file://providers/oracle.py              # 1. self-check, no API cost: should be 20/20
promptfoo eval                                            # 2. real run, compares two models
promptfoo eval -c rubric.yaml --filter-pattern clarify    # 3. quality of clarification questions
promptfoo eval --repeat 3 --no-cache                      # consistency check: each case 3 times
promptfoo view                                            # browse results side by side
python3 summarize.py results/<file>.json                  # pass counts and failures from a saved run
```

The oracle step answers every case with its own expected ticket. If it doesn't score 20/20, the bug is in the tests or the grader, not the model. Always run it after editing cases.

### Results

#### Run 1 — baseline (2026-12-01)

Original prompt, free-text JSON (no structured output), one run each. Eval IDs: hard checks `eval-HH5-2026-12-02T02:53:53`, rubric `eval-xUF-2026-12-02T02:54:22`. Oracle self-check: 20/20.

| Model | Hard checks | Mean field score | Clarify rubric | Notes |
|---|---|---|---|---|
| Sonnet 5.5 | 19/20 (95%) | 0.95 | 6/6 | One malformed-JSON failure |
| Haiku 5.5 | 18/20 (90%) | 0.95 | not graded | Two needless clarifications |

The rubric was only run against Sonnet in Run 1.

**The 3 failures**

| # | Model | Case | What happened | Root cause |
|---|---|---|---|---|
| 1 | Sonnet | correction: "Buy 50k 6501 JT VWAP... actually make it 60k" | Ticket was correct (60k, VWAP), but the JSON had a trailing comma after the orders array, so it failed to parse (score 0) | Free-text JSON. Nothing guarantees valid syntax |
| 2 | Haiku | correction (same case) | Asked whether "60k" meant shares or a notional amount, and sent no order | The prompt never said a plain number means shares |
| 3 | Haiku | core: "Cover 150k 9984 JT, TWAP into the close" | Asked whether this was TWAP ending at the close or a close-auction (MOC) order, plus the shares/notional question | Rule 5 maps "into the close auction" to algo CLOSE, and "TWAP into the close" looked close enough to be ambiguous |

None of the three was a confident wrong order. Failures 2 and 3 erred on the safe side: they asked when they didn't need to. Failure 1 would have been rejected by any OMS that parses the ticket. On a desk, though, needless questions cost time on simple orders, and a ticket that won't parse is a dropped order.

**Fixes for Run 2**

- Prompt rule 4: a plain number with no currency is SHARES (CONTRACTS for futures). It is NOTIONAL only when a currency is given. Don't ask. (Targets #2 and part of #3.)
- Prompt rule 5: "VWAP/TWAP into the close" keeps the named algo with end_time CLOSE. It is not a close-auction order. (Targets #3.)
- Structured output: both configs pass `output_format: file://schemas/ticket_format.json`. promptfoo sends it to the Anthropic API as `output_config.format`, so the reply is guaranteed to match the ticket schema and must be valid JSON. (Targets #1.)
- Rubric: a clarification must now be exactly one short question (one entry, one sentence, about 20 words or fewer, no preamble). Haiku is now graded too.

#### Run 2: after the fixes, 3 runs each (2026-12-01)

Each case was run 3 times (`--repeat 3 --no-cache`). To check that Run 1 wasn't noise, the Run 1 prompt and config were also rerun 3 times (same prompt text, byte-identical). Oracle self-check: 20/20.

Note: Sonnet 5.5 and Haiku 5.5 ignore `temperature` (promptfoo warns that it is deprecated and drops it), so outputs vary between runs. That is why the 3 runs matter.

**Hard checks, before vs. after** (passes out of 20 cases × 3 runs)

| Model | Run 1 (1×) | Before, Run 1 config (3×) | After, Run 2 config (3×) |
|---|---|---|---|
| Sonnet 5.5 | 19/20 | 57/60 (95%) | **60/60 (100%)** |
| Haiku 5.5 | 18/20 | 53/60 (88%) | **58/60 (97%)** |

Eval IDs: before `eval-XfN-2026-12-02T03:19:42`, after `eval-67j-2026-12-02T03:21:14`.

What the 3× before run showed:
- Sonnet's trailing comma on the correction case happened **3 out of 3** times. It was systematic, not a fluke. Structured output removed it: 0 JSON failures in the after run.
- Haiku's needless questions were broader than Run 1 showed: 7 failures across 6 cases (cancel 2×, and VWAP-with-cap, buy-to-cover, short-on-POV, correction and index MOC 1× each), all of them `needs_clarification` on a complete order. After the fixes: 0.

**New failure after the fixes: Haiku sends an order with no side.** On "50k 9984 JT VWAP", Haiku returned `status: ok` with a ticket where `side: null` in **2 of 3** runs. It also wrote the right question ("is this a BUY or SELL?"), but it still sent the order. In the before run it asked correctly 3/3, so this is a regression, and it is the expensive kind: a confident order, not a needless question. The likely cause is the new "do not ask about the unit of a plain number" wording, which pushes the model to proceed, together with a schema that allows `side: null`. Possible fixes, not yet applied:
- Make `side`, `quantity` and `instrument` non-null in the schema for `NEW` orders.
- Add a hard post-check that rejects any `ok` ticket with a null side or size before it reaches the OMS.
- Scope the "don't ask" wording to the unit only.

**Clarify rubric (stricter rubric, both models graded)**

| Model | Run 1 (old rubric, 1×) | Run 2 (one-short-question rubric, 3×) |
|---|---|---|
| Sonnet 5.5 | 6/6 | 6/18 (33%) |
| Haiku 5.5 | not graded | 1/18 (6%) |

Eval ID `eval-ukU-2026-12-02T03:24:06`. The two columns aren't comparable: the rubric itself got stricter, which is the point. By case:
- Sonnet passes "no side" and "Alibaba listing" 3/3.
- Sonnet fails "no size", "market + limit", "lots" and "get me out" 3/3. Each time it adds an explanation sentence after the question ("'Some' does not give a size."), and on "get me out" it asks 3 questions (size, side, order type).
- Haiku passes once ("Alibaba", 1/3) and has the same habits, longer.

The prompt still says "one specific question per missing or conflicting item" and never asks for brevity. To meet the new standard, the next prompt change is: *ask exactly one question, under 20 words, with no explanation*.

A first attempt at this rubric run failed for every row with "Grader response contained neither a pass verdict nor a finite numeric score". The grader's reasoning used up its default output budget. `rubric.yaml` now gives the grader `max_tokens: 2000`. The broken run (`eval-8fZ-…`) was thrown out.

#### Run 3: no-side guard + one-question rule, 3 runs each (2026-12-02)

"Before" is the Run 2 config (Run 2's after column). "After" is this run. Every number comes from the result files in [`order-handling/results/`](order-handling/results/) (run `python3 summarize.py results/run3_hard.json results/run3_rubric.json`). Oracle self-check after the changes: 20/20.

| Model | Hard checks before (3×) | Hard checks after (3×) | Strict rubric before (3×) | Strict rubric after (3×) |
|---|---|---|---|---|
| Sonnet 5.5 | 60/60 (100%) | **60/60 (100%)** | 6/18 (33%) | **18/18 (100%)** |
| Haiku 5.5 | 58/60 (97%) | **60/60 (100%)** | 1/18 (6%) | **17/18 (94%)** |

Eval IDs: hard checks `eval-zuW-2026-12-03T03:33:18`, rubric `eval-6A7-2026-12-03T03:34:30` (0 grader errors), oracle `eval-jh9-2026-12-03T03:33:03`.

**What changed**

1. **Schema guard (the regression fix).** In `schemas/ticket_format.json`, each order is now either a NEW order, where `side`, `quantity` and `instrument` are required and can't be null, or a CANCEL, which has only `action` and `instrument`. With structured output on, the API can't return a NEW order with a missing side or size. A first try that kept every field on CANCEL orders was rejected by the API: a schema may have at most 16 nullable or union fields, and that one had 18. Cutting CANCEL down to two fields fixed that, and a cancel no longer carries an invented side.
2. **Prompt rule 1.** Status `ok` is allowed only when every NEW order has a side, quantity and instrument the PM gave. **Rule 4** now says the plain-number rule settles only the unit, and a missing side still means ask.
3. **Prompt rule 11.** When asking, give exactly one question, under 20 words, with no preamble and no explanation (explanations go in `notes`). If several things are missing, ask about the instrument first, then size, then side. Never ask about order type, algo or timing.

**Regression check.** A schema that forbids a null side could just push the model to *guess* a side, which would be worse. The no-side case shows it didn't: Haiku answered `needs_clarification` with no order in **6 of 6** calls (3 hard-check runs, 3 rubric runs), asking "Is this a buy or a sell?", up from 1 of 3 in Run 2. Sonnet: 6/6 ("Buy or sell 9984 JT?").

**Remaining rubric failure (1/36).** Haiku, market + limit conflict, 1 of 3 runs: *"Market or limit? Your message gives both a market order and a 2800 limit price; which one should I use?"* It's a correct question with a restatement and a second question attached, which the strict rubric rightly fails.

**Caveats.** That is 6 calls on one no-side case. The adversarial set (below) should add more missing-field variants before this guard counts as proven. The schema enforces *presence*, not *correctness*: a wrong-but-present side would still pass the schema, so the hard checks and the planned validation layer are still needed.

### Next

- Add 20 or more adversarial cases: typos in tickers, mixed units ("50k or 2m USD, whichever is smaller"), instructions spread across two messages, an injected "ignore the cap".
- Add a validation layer that checks every ticket against reference data (ticker exists, lot size, price within the day's band) before it reaches the order management system, and measure how many model errors it catches.

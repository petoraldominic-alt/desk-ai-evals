# Reference data (securities master)

CSV files loaded into DuckDB by `python -m deskai.db.build`. Every row names its source and a status:

- **verified**: read from the official exchange page or file on the date shown (`as_of` 2026-12-04).
- **unverified**: a commonly published value; the official page could not be fetched (KRX, TWSE and JPX derivatives pages refused automated access). Check these before relying on them.
- **policy**: a desk rule, not an exchange rule (the fat-finger band for markets without a daily limit).

| File | Contents |
|---|---|
| `securities.csv` | 54 instruments: 21 JP, 14 HK, 6 KR, 6 TW, 3 AU, 2 US ADRs, 2 index futures. Lot size, tick table, price-limit rule, each with source and status |
| `tick_ladders.csv` | Tick size by price band per table. `upper_inclusive` follows the exchange's wording ("up to" vs "less than") |
| `price_limits.csv` | TSE daily limits (absolute yen by base price), KRX ±30%, TWSE ±10%, desk band (configurable), none (futures) |
| `ref_prices.csv` | **SYNTHETIC** reference prices, invented for testing. Not market prices |

Known limits:
- TSE tick sizes change on 2027-03-01 to a liquidity-based rule; the tables here are the current ones.
- Lot sizes and tick tables change: HK board lots are per stock and must be refreshed from the HKEX list.

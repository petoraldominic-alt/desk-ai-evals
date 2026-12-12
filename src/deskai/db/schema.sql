-- deskai shared database. Phase 1: reference data. Later phases add orders, fills, positions, reports.
CREATE TABLE securities (
    ticker              VARCHAR PRIMARY KEY,
    name                VARCHAR NOT NULL,
    asset_class         VARCHAR NOT NULL CHECK (asset_class IN ('EQUITY', 'FUTURE')),
    exchange_mic        VARCHAR NOT NULL,
    currency            VARCHAR NOT NULL,
    lot_size            INTEGER NOT NULL CHECK (lot_size > 0),
    lot_size_source     VARCHAR NOT NULL,
    lot_size_status     VARCHAR NOT NULL CHECK (lot_size_status IN ('verified', 'unverified')),
    tick_table          VARCHAR NOT NULL,
    tick_table_source   VARCHAR NOT NULL,
    tick_table_status   VARCHAR NOT NULL CHECK (tick_table_status IN ('verified', 'unverified')),
    price_limit_rule    VARCHAR NOT NULL,
    price_limit_source  VARCHAR NOT NULL,
    price_limit_status  VARCHAR NOT NULL CHECK (price_limit_status IN ('verified', 'unverified', 'policy')),
    contract_multiplier INTEGER,
    as_of               DATE NOT NULL,
    notes               VARCHAR
);
CREATE TABLE tick_ladders (
    tick_table      VARCHAR NOT NULL,
    price_lower     DOUBLE NOT NULL,          -- exclusive
    price_upper     DOUBLE,                   -- NULL = no upper bound
    upper_inclusive BOOLEAN NOT NULL,
    tick            DOUBLE NOT NULL CHECK (tick > 0),
    source          VARCHAR NOT NULL,
    status          VARCHAR NOT NULL
);
CREATE TABLE price_limits (
    rule           VARCHAR NOT NULL,
    base_from_incl DOUBLE NOT NULL,
    base_to_excl   DOUBLE,
    limit_abs      DOUBLE,
    limit_pct      VARCHAR,                   -- number, or 'config:<key>' for desk policy
    source         VARCHAR NOT NULL,
    status         VARCHAR NOT NULL
);
CREATE TABLE ref_prices (
    ticker     VARCHAR NOT NULL REFERENCES securities (ticker),
    price_date DATE NOT NULL,
    ref_price  DOUBLE NOT NULL CHECK (ref_price > 0),
    synthetic  BOOLEAN NOT NULL,
    source     VARCHAR NOT NULL,
    PRIMARY KEY (ticker, price_date)
);
CREATE TABLE desk_config (
    key   VARCHAR PRIMARY KEY,
    value VARCHAR NOT NULL,
    note  VARCHAR
);

-- Phase 2: trading sessions. Local exchange time; a CLOSE_AUCTION row is the
-- order-input window, matched once at end_local. LUNCH = no matching.
CREATE TABLE sessions (
    exchange_mic VARCHAR NOT NULL,
    timezone     VARCHAR NOT NULL,
    seq          INTEGER NOT NULL,
    phase        VARCHAR NOT NULL CHECK (phase IN ('CONTINUOUS', 'LUNCH', 'CLOSE_AUCTION')),
    start_local  VARCHAR NOT NULL,
    end_local    VARCHAR NOT NULL,
    source       VARCHAR NOT NULL,
    status       VARCHAR NOT NULL CHECK (status IN ('verified', 'unverified', 'interpretation')),
    PRIMARY KEY (exchange_mic, seq)
);

-- Phase 2: SYNTHETIC market simulation inputs and output.
CREATE TABLE sim_params (
    ticker        VARCHAR PRIMARY KEY REFERENCES securities (ticker),
    adv_shares    BIGINT NOT NULL CHECK (adv_shares > 0),
    daily_vol_pct DOUBLE NOT NULL CHECK (daily_vol_pct > 0),
    spread_bps    DOUBLE NOT NULL CHECK (spread_bps > 0),
    source        VARCHAR NOT NULL
);
CREATE TABLE sim_assumptions (
    exchange_mic         VARCHAR PRIMARY KEY,
    close_auction_share  DOUBLE NOT NULL,
    lunch_gap_minutes    DOUBLE NOT NULL,
    profile_open_weight  DOUBLE NOT NULL,
    profile_close_weight DOUBLE NOT NULL,
    note                 VARCHAR NOT NULL
);
CREATE TABLE market_bars (
    ticker     VARCHAR NOT NULL,
    trade_date DATE NOT NULL,
    ts_local   TIMESTAMP NOT NULL,   -- minute start (CONTINUOUS) or uncross time (CLOSE_AUCTION), exchange local time
    phase      VARCHAR NOT NULL,
    open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, vwap DOUBLE,
    volume     BIGINT NOT NULL,
    seed       BIGINT NOT NULL,
    synthetic  BOOLEAN NOT NULL,
    PRIMARY KEY (ticker, ts_local)
);

-- Phase 2: FICTIONAL brokers (synthetic parameters), simulated parent orders and fills.
CREATE TABLE brokers (
    broker      VARCHAR PRIMARY KEY,
    impact_y    DOUBLE NOT NULL,
    spread_paid DOUBLE NOT NULL,
    noise_bps   DOUBLE NOT NULL,
    note        VARCHAR NOT NULL
);
CREATE TABLE orders (
    order_id              VARCHAR PRIMARY KEY,
    trade_date            DATE NOT NULL,
    ticker                VARCHAR NOT NULL,
    side                  VARCHAR NOT NULL,
    quantity              BIGINT NOT NULL,
    algo                  VARCHAR NOT NULL,
    broker                VARCHAR NOT NULL,
    max_participation_pct DOUBLE,
    limit_price           DOUBLE,
    start_local           TIMESTAMP NOT NULL,
    end_local             TIMESTAMP NOT NULL,
    arrival_price         DOUBLE NOT NULL,
    filled_quantity       BIGINT NOT NULL,
    seed                  BIGINT NOT NULL
);
CREATE TABLE fills (
    order_id   VARCHAR NOT NULL,
    ts_local   TIMESTAMP NOT NULL,
    phase      VARCHAR NOT NULL,
    quantity   BIGINT NOT NULL CHECK (quantity > 0),
    price      DOUBLE NOT NULL,
    bar_vwap   DOUBLE NOT NULL,
    impact_bps DOUBLE NOT NULL,
    spread_bps DOUBLE NOT NULL,
    noise_bps  DOUBLE NOT NULL
);

-- Phase 3: reconciliation reference data. Real calendars and cycles (each with a
-- source and status); FICTIONAL commission schedule. See evals/recon/DEFINITIONS.md.
CREATE TABLE market_holidays (
    exchange_mic VARCHAR NOT NULL,
    date         DATE NOT NULL,
    name         VARCHAR NOT NULL,
    closed_for   VARCHAR NOT NULL CHECK (closed_for IN ('trading_and_settlement', 'trading_only')),
    source       VARCHAR NOT NULL,
    status       VARCHAR NOT NULL CHECK (status IN ('verified', 'unverified')),
    note         VARCHAR,
    PRIMARY KEY (exchange_mic, date)
);
CREATE TABLE calendar_coverage (
    exchange_mic VARCHAR PRIMARY KEY,
    from_date    DATE NOT NULL,
    to_date      DATE NOT NULL,
    source       VARCHAR NOT NULL,
    status       VARCHAR NOT NULL,
    note         VARCHAR
);
CREATE TABLE settlement_cycles (
    exchange_mic VARCHAR PRIMARY KEY,
    cycle_days   INTEGER NOT NULL CHECK (cycle_days >= 0),
    source       VARCHAR NOT NULL,
    status       VARCHAR NOT NULL CHECK (status IN ('verified', 'unverified')),
    note         VARCHAR
);
CREATE TABLE currencies (
    currency   VARCHAR PRIMARY KEY,
    minor_unit INTEGER NOT NULL CHECK (minor_unit BETWEEN 0 AND 4),
    source     VARCHAR NOT NULL,
    status     VARCHAR NOT NULL
);
CREATE TABLE regulatory_notes (
    topic  VARCHAR NOT NULL,
    market VARCHAR NOT NULL,
    note   VARCHAR NOT NULL,
    source VARCHAR NOT NULL,
    status VARCHAR NOT NULL CHECK (status IN ('verified', 'unverified', 'policy'))
);
CREATE TABLE commission_schedule (
    broker   VARCHAR NOT NULL,
    currency VARCHAR NOT NULL,
    rate_bps DOUBLE NOT NULL CHECK (rate_bps >= 0),
    minimum  DOUBLE NOT NULL CHECK (minimum >= 0),
    note     VARCHAR NOT NULL,
    PRIMARY KEY (broker, currency)
);

-- Phase 3: the three reconciliation sources (SYNTHETIC) and the breaks found.
CREATE TABLE executions (            -- truth: execution reports, one per order per interval
    exec_id    VARCHAR PRIMARY KEY,
    order_id   VARCHAR NOT NULL,
    broker     VARCHAR NOT NULL,
    side       VARCHAR NOT NULL,
    quantity   BIGINT NOT NULL CHECK (quantity > 0),
    price      DOUBLE NOT NULL,
    ts_local   TIMESTAMP NOT NULL
);
CREATE TABLE blotter_orders (
    order_id        VARCHAR NOT NULL,
    ticker          VARCHAR NOT NULL,
    side            VARCHAR NOT NULL,
    broker          VARCHAR NOT NULL,
    trade_date      DATE NOT NULL,
    settlement_date DATE NOT NULL,
    currency        VARCHAR NOT NULL,
    commission      DOUBLE NOT NULL
);
CREATE TABLE blotter_execs (
    order_id VARCHAR NOT NULL,
    exec_id  VARCHAR NOT NULL,       -- not unique: a duplicate booking repeats it
    quantity BIGINT NOT NULL,
    price    DOUBLE NOT NULL
);
CREATE TABLE broker_lines (
    broker   VARCHAR NOT NULL,
    order_id VARCHAR NOT NULL,
    exec_id  VARCHAR NOT NULL,
    line_no  INTEGER NOT NULL,       -- (exec_id, line_no) repeated = duplicate
    quantity BIGINT NOT NULL,
    price    DOUBLE NOT NULL,
    ts_utc   TIMESTAMP NOT NULL
);
CREATE TABLE broker_confirms (
    broker          VARCHAR NOT NULL,
    order_id        VARCHAR NOT NULL,
    ticker          VARCHAR NOT NULL,
    side            VARCHAR NOT NULL,
    quantity        BIGINT NOT NULL,
    avg_price       DOUBLE NOT NULL,
    gross           DOUBLE NOT NULL,
    commission      DOUBLE NOT NULL,
    trade_date      DATE NOT NULL,
    settlement_date DATE NOT NULL,
    currency        VARCHAR NOT NULL,
    remark          VARCHAR
);
CREATE TABLE recon_breaks (          -- the matcher's output (code), one row per break
    trade_date        DATE NOT NULL,
    order_id          VARCHAR NOT NULL,
    exec_id           VARCHAR,
    break_type        VARCHAR NOT NULL,
    wrong_side        VARCHAR NOT NULL CHECK (wrong_side IN ('broker', 'internal')),
    field             VARCHAR NOT NULL,
    our_value         VARCHAR NOT NULL,
    broker_value      VARCHAR NOT NULL,
    correct_value     VARCHAR NOT NULL,
    currency          VARCHAR NOT NULL,
    cash_impact_local DOUBLE NOT NULL,
    compliance_relevant BOOLEAN NOT NULL,
    recipient         VARCHAR NOT NULL,
    counterparty      VARCHAR
);

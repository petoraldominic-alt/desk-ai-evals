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

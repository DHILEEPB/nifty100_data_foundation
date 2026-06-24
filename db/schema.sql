-- db/schema.sql
-- NIFTY100 Data Foundation — SQLite DDL
-- -----------------------------------------------------------------------
-- Design decisions:
--   1. PRAGMA foreign_keys = ON is required at connection time, not schema
--      time (SQLite doesn't persist this). The loader and validator both
--      set it. Added here as a reminder.
--   2. All monetary figures stored as REAL (crore INR unless noted).
--      Ratios stored as REAL (decimal form, not percentage). E.g. OPM of
--      20% is stored as 0.20.
--   3. No auto-increment IDs for financial tables — (ticker, year) is the
--      natural composite PK and is stable across loads.
--   4. Indexes added on all FK columns and common filter columns (year,
--      sector, price_date). SQLite doesn't auto-index FKs.
--   5. companies.active_flag = 1 for current NIFTY100 constituents.
--      Delisted companies that appear in historical files get active_flag = 0.
-- -----------------------------------------------------------------------

PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

-- -----------------------------------------------------------------------
-- sectors — lookup table loaded first (no FK dependencies)
-- -----------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS sectors (
    sector_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    sector_name  TEXT    NOT NULL UNIQUE,
    industry     TEXT,
    description  TEXT,
    created_at   TEXT    DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_sectors_name ON sectors (sector_name);

-- -----------------------------------------------------------------------
-- companies — master entity table
-- -----------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS companies (
    ticker          TEXT    PRIMARY KEY,
    company_name    TEXT    NOT NULL,
    sector          TEXT,
    industry        TEXT,
    market_cap_cr   REAL,           -- crore INR as of snapshot date
    market_cap_cat  TEXT,           -- 'Large Cap', 'Mid Cap', 'Small Cap'
    nse_listed      INTEGER DEFAULT 1,
    bse_listed      INTEGER DEFAULT 1,
    active_flag     INTEGER DEFAULT 1,  -- 0 = delisted / removed from index
    founded_year    INTEGER,
    hq_city         TEXT,
    website         TEXT,
    created_at      TEXT    DEFAULT (datetime('now')),
    FOREIGN KEY (sector) REFERENCES sectors (sector_name)
        ON UPDATE CASCADE
        ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_companies_sector      ON companies (sector);
CREATE INDEX IF NOT EXISTS idx_companies_active_flag ON companies (active_flag);

-- -----------------------------------------------------------------------
-- profitandloss — annual P&L, one row per (ticker, year)
-- -----------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS profitandloss (
    ticker                  TEXT    NOT NULL,
    year                    INTEGER NOT NULL,
    sales                   REAL,           -- Net sales / revenue (cr)
    other_income            REAL,
    total_income            REAL,
    raw_material_cost       REAL,
    change_in_inventory     REAL,
    employee_cost           REAL,
    other_expenses          REAL,
    ebitda                  REAL,
    depreciation            REAL,
    ebit                    REAL,
    interest                REAL,
    profit_before_tax       REAL,
    tax                     REAL,
    net_profit              REAL,
    eps                     REAL,           -- Basic EPS (INR)
    dividend_per_share      REAL,
    operating_profit_margin REAL,           -- Decimal: 0.20 = 20%
    net_profit_margin       REAL,
    created_at              TEXT    DEFAULT (datetime('now')),
    PRIMARY KEY (ticker, year),
    FOREIGN KEY (ticker) REFERENCES companies (ticker)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_pl_year   ON profitandloss (year);
CREATE INDEX IF NOT EXISTS idx_pl_ticker ON profitandloss (ticker);

-- -----------------------------------------------------------------------
-- balancesheet — annual BS, one row per (ticker, year)
-- -----------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS balancesheet (
    ticker                  TEXT    NOT NULL,
    year                    INTEGER NOT NULL,
    -- Assets
    cash_and_equivalents    REAL,
    investments             REAL,
    trade_receivables       REAL,
    inventory               REAL,
    other_current_assets    REAL,
    total_current_assets    REAL,
    fixed_assets            REAL,
    cwip                    REAL,           -- Capital Work In Progress
    intangible_assets       REAL,
    other_non_current_assets REAL,
    total_non_current_assets REAL,
    total_assets            REAL,
    -- Liabilities & Equity
    share_capital           REAL,
    reserves_surplus        REAL,
    total_equity            REAL,
    long_term_borrowings    REAL,
    deferred_tax_liability  REAL,
    other_long_term_liab    REAL,
    total_non_current_liab  REAL,
    trade_payables          REAL,
    short_term_borrowings   REAL,
    other_current_liab      REAL,
    total_current_liab      REAL,
    total_liabilities       REAL,
    created_at              TEXT    DEFAULT (datetime('now')),
    PRIMARY KEY (ticker, year),
    FOREIGN KEY (ticker) REFERENCES companies (ticker)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_bs_year   ON balancesheet (year);
CREATE INDEX IF NOT EXISTS idx_bs_ticker ON balancesheet (ticker);

-- -----------------------------------------------------------------------
-- cashflow — annual CF statement
-- -----------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS cashflow (
    ticker                  TEXT    NOT NULL,
    year                    INTEGER NOT NULL,
    operating_cash_flow     REAL,
    capex                   REAL,           -- Negative = outflow
    free_cash_flow          REAL,           -- OCF + CapEx (if CapEx is stored negative)
    investing_cash_flow     REAL,
    financing_cash_flow     REAL,
    net_cash_flow           REAL,
    dividends_paid          REAL,
    debt_repayment          REAL,
    created_at              TEXT    DEFAULT (datetime('now')),
    PRIMARY KEY (ticker, year),
    FOREIGN KEY (ticker) REFERENCES companies (ticker)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_cf_year   ON cashflow (year);
CREATE INDEX IF NOT EXISTS idx_cf_ticker ON cashflow (ticker);

-- -----------------------------------------------------------------------
-- analysis — analyst estimates / targets / ratings
-- -----------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS analysis (
    ticker              TEXT    NOT NULL,
    year                INTEGER NOT NULL,
    analyst_rating      TEXT,       -- 'Buy', 'Hold', 'Sell', 'Strong Buy', 'Strong Sell'
    target_price        REAL,
    upside_pct          REAL,       -- Decimal
    consensus_eps_est   REAL,
    consensus_rev_est   REAL,
    no_of_analysts      INTEGER,
    created_at          TEXT    DEFAULT (datetime('now')),
    PRIMARY KEY (ticker, year),
    FOREIGN KEY (ticker) REFERENCES companies (ticker)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_analysis_year ON analysis (year);

-- -----------------------------------------------------------------------
-- documents — qualitative source document metadata
-- -----------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS documents (
    doc_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker          TEXT    NOT NULL,
    doc_type        TEXT,       -- 'Annual Report', 'Investor Presentation', 'Earnings Call'
    doc_year        INTEGER,
    doc_url         TEXT,
    notes           TEXT,
    created_at      TEXT    DEFAULT (datetime('now')),
    FOREIGN KEY (ticker) REFERENCES companies (ticker)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_docs_ticker ON documents (ticker);
CREATE INDEX IF NOT EXISTS idx_docs_year   ON documents (doc_year);

-- -----------------------------------------------------------------------
-- prosandcons — qualitative investment thesis points
-- -----------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS prosandcons (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker      TEXT    NOT NULL,
    point_type  TEXT    NOT NULL CHECK (point_type IN ('Pro', 'Con')),
    point_text  TEXT    NOT NULL,
    source      TEXT,
    as_of_year  INTEGER,
    created_at  TEXT    DEFAULT (datetime('now')),
    FOREIGN KEY (ticker) REFERENCES companies (ticker)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_pc_ticker ON prosandcons (ticker);
CREATE INDEX IF NOT EXISTS idx_pc_type   ON prosandcons (point_type);

-- -----------------------------------------------------------------------
-- stock_prices — daily OHLCV data
-- -----------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS stock_prices (
    ticker      TEXT    NOT NULL,
    price_date  TEXT    NOT NULL,   -- ISO 8601: YYYY-MM-DD
    open_price  REAL,
    high_price  REAL,
    low_price   REAL,
    close_price REAL    NOT NULL,
    volume      INTEGER,
    adj_close   REAL,
    PRIMARY KEY (ticker, price_date),
    FOREIGN KEY (ticker) REFERENCES companies (ticker)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    CHECK (close_price > 0),
    CHECK (high_price IS NULL OR high_price >= low_price)
);

CREATE INDEX IF NOT EXISTS idx_sp_ticker    ON stock_prices (ticker);
CREATE INDEX IF NOT EXISTS idx_sp_date      ON stock_prices (price_date);
CREATE INDEX IF NOT EXISTS idx_sp_tic_date  ON stock_prices (ticker, price_date);

-- -----------------------------------------------------------------------
-- financial_ratios — pre-computed and derived ratios
-- -----------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS financial_ratios (
    ticker          TEXT    NOT NULL,
    year            INTEGER NOT NULL,
    pe_ratio        REAL,
    pb_ratio        REAL,
    ev_ebitda       REAL,
    roe             REAL,   -- Return on equity (decimal)
    roce            REAL,   -- Return on capital employed (decimal)
    roa             REAL,
    debt_to_equity  REAL,
    current_ratio   REAL,
    quick_ratio     REAL,
    dividend_yield  REAL,
    fcf_yield       REAL,
    created_at      TEXT    DEFAULT (datetime('now')),
    PRIMARY KEY (ticker, year),
    FOREIGN KEY (ticker) REFERENCES companies (ticker)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_fr_year   ON financial_ratios (year);
CREATE INDEX IF NOT EXISTS idx_fr_ticker ON financial_ratios (ticker);

-- -----------------------------------------------------------------------
-- peer_groups — peer mapping (many peers per company)
-- -----------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS peer_groups (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker          TEXT    NOT NULL,
    peer_ticker     TEXT    NOT NULL,
    peer_name       TEXT,
    similarity_basis TEXT,  -- 'Sector', 'Business Model', 'Market Cap', 'Custom'
    created_at      TEXT    DEFAULT (datetime('now')),
    UNIQUE (ticker, peer_ticker),
    FOREIGN KEY (ticker)      REFERENCES companies (ticker)
        ON UPDATE CASCADE ON DELETE CASCADE,
    FOREIGN KEY (peer_ticker) REFERENCES companies (ticker)
        ON UPDATE CASCADE ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_pg_ticker      ON peer_groups (ticker);
CREATE INDEX IF NOT EXISTS idx_pg_peer_ticker ON peer_groups (peer_ticker);

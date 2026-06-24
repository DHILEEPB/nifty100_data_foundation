-- notebooks/exploratory_queries.sql
-- NIFTY100 Data Foundation — Sprint 1 Exploratory Queries
-- ---------------------------------------------------------
-- These were the first queries run after `make load` to sanity-check
-- the data before starting any analysis. Not optimised for performance —
-- clarity takes priority here.
--
-- Run against: db/nifty100.db
-- SQLite version: 3.41+
-- Usage: sqlite3 db/nifty100.db < notebooks/exploratory_queries.sql
-- ---------------------------------------------------------


-- Q01 — Basic health check: row counts across all tables
-- -------------------------------------------------------
-- First thing to run after a load. If any count is 0, something broke.

SELECT 'companies'        AS tbl, COUNT(*) AS cnt FROM companies
UNION ALL
SELECT 'profitandloss',            COUNT(*) FROM profitandloss
UNION ALL
SELECT 'balancesheet',             COUNT(*) FROM balancesheet
UNION ALL
SELECT 'cashflow',                 COUNT(*) FROM cashflow
UNION ALL
SELECT 'analysis',                 COUNT(*) FROM analysis
UNION ALL
SELECT 'documents',                COUNT(*) FROM documents
UNION ALL
SELECT 'prosandcons',              COUNT(*) FROM prosandcons
UNION ALL
SELECT 'sectors',                  COUNT(*) FROM sectors
UNION ALL
SELECT 'stock_prices',             COUNT(*) FROM stock_prices
UNION ALL
SELECT 'financial_ratios',         COUNT(*) FROM financial_ratios
UNION ALL
SELECT 'peer_groups',              COUNT(*) FROM peer_groups;


-- Q02 — Year coverage per company (P&L)
-- ----------------------------------------
-- Shows min/max year and count. Any company with fewer than 5 years
-- of data should be explained (recently listed, or data gap).

SELECT
    ticker,
    MIN(year)             AS earliest_year,
    MAX(year)             AS latest_year,
    COUNT(DISTINCT year)  AS year_count,
    MAX(year) - MIN(year) + 1 - COUNT(DISTINCT year) AS missing_years
FROM profitandloss
GROUP BY ticker
HAVING missing_years > 0
ORDER BY missing_years DESC, ticker;


-- Q03 — Top 10 companies by revenue (FY2023)
-- --------------------------------------------
-- Quick sanity check. Expect Reliance, TCS, HDFC Bank near the top.
-- If Reliance isn't #1 by revenue, something is wrong with the data.

SELECT
    p.ticker,
    c.company_name,
    c.sector,
    ROUND(p.sales / 1000.0, 1) AS revenue_kcr   -- in thousands of crore
FROM profitandloss p
JOIN companies c ON p.ticker = c.ticker
WHERE p.year = 2023
ORDER BY p.sales DESC
LIMIT 10;


-- Q04 — Sector-wise average OPM (FY2023)
-- -----------------------------------------
-- Operating margins vary a lot by sector. This tells us if the data
-- makes intuitive sense (IT should be high, manufacturing moderate, etc.)
-- Exclude financial companies — OPM is not a meaningful metric for them.

SELECT
    c.sector,
    COUNT(DISTINCT p.ticker)                   AS companies,
    ROUND(AVG(p.operating_profit_margin) * 100, 1) AS avg_opm_pct,
    ROUND(MIN(p.operating_profit_margin) * 100, 1) AS min_opm_pct,
    ROUND(MAX(p.operating_profit_margin) * 100, 1) AS max_opm_pct
FROM profitandloss p
JOIN companies c ON p.ticker = c.ticker
WHERE p.year = 2023
  AND c.sector NOT IN ('Banking', 'Financial Services', 'Insurance')
  AND p.operating_profit_margin IS NOT NULL
GROUP BY c.sector
ORDER BY avg_opm_pct DESC;


-- Q05 — Free cash flow vs net profit (FY2023)
-- ---------------------------------------------
-- Companies where FCF >> net profit are generating real cash.
-- Companies where FCF << net profit may have working capital issues
-- or aggressive revenue recognition. Useful for quick screening.

SELECT
    p.ticker,
    c.company_name,
    ROUND(p.net_profit, 0)      AS net_profit_cr,
    ROUND(cf.free_cash_flow, 0) AS fcf_cr,
    ROUND(cf.free_cash_flow / NULLIF(p.net_profit, 0), 2) AS fcf_to_profit_ratio
FROM profitandloss p
JOIN cashflow cf    ON p.ticker = cf.ticker AND p.year = cf.year
JOIN companies c    ON p.ticker = c.ticker
WHERE p.year = 2023
  AND p.net_profit > 0
  AND cf.free_cash_flow IS NOT NULL
ORDER BY fcf_to_profit_ratio DESC
LIMIT 15;


-- Q06 — Debt-to-equity trend for a specific company (TATAMOTORS)
-- ---------------------------------------------------------------
-- Five-year D/E trend. Used during Day 06 manual spot-check.
-- Replace TATAMOTORS with any ticker to inspect.

SELECT
    b.year,
    ROUND(b.long_term_borrowings, 0)  AS ltd_cr,
    ROUND(b.total_equity, 0)          AS equity_cr,
    ROUND(b.long_term_borrowings / NULLIF(b.total_equity, 0), 2) AS de_ratio
FROM balancesheet b
WHERE b.ticker = 'TATAMOTORS'
ORDER BY b.year;


-- Q07 — Price performance: 52-week high vs current (as of snapshot)
-- ------------------------------------------------------------------
-- Useful for initial screening. Companies trading near 52-week lows
-- might be interesting for a value screen.
-- Note: 'current' here = most recent date in stock_prices table.

WITH latest_date AS (
    SELECT MAX(price_date) AS max_dt FROM stock_prices
),
highs AS (
    SELECT
        ticker,
        MAX(close_price) AS high_52w,
        MIN(close_price) AS low_52w
    FROM stock_prices
    WHERE price_date >= DATE((SELECT max_dt FROM latest_date), '-365 days')
    GROUP BY ticker
),
current_price AS (
    SELECT sp.ticker, sp.close_price AS current_close
    FROM stock_prices sp
    JOIN latest_date ld ON sp.price_date = ld.max_dt
)
SELECT
    h.ticker,
    c.company_name,
    ROUND(cp.current_close, 2)   AS price,
    ROUND(h.high_52w, 2)         AS high_52w,
    ROUND(h.low_52w, 2)          AS low_52w,
    ROUND((cp.current_close - h.high_52w) / h.high_52w * 100, 1) AS pct_from_high
FROM highs h
JOIN current_price cp ON h.ticker = cp.ticker
JOIN companies c       ON h.ticker = c.ticker
ORDER BY pct_from_high ASC
LIMIT 15;


-- Q08 — Companies with improving ROE over 3 years
-- -------------------------------------------------
-- A simple momentum signal: ROE increasing for 3 consecutive years
-- is often associated with quality improvement.

SELECT
    r1.ticker,
    c.company_name,
    ROUND(r1.roe * 100, 1) AS roe_fy21,
    ROUND(r2.roe * 100, 1) AS roe_fy22,
    ROUND(r3.roe * 100, 1) AS roe_fy23
FROM financial_ratios r1
JOIN financial_ratios r2 ON r1.ticker = r2.ticker AND r2.year = r1.year + 1
JOIN financial_ratios r3 ON r1.ticker = r3.ticker AND r3.year = r1.year + 2
JOIN companies c          ON r1.ticker = c.ticker
WHERE r1.year = 2021
  AND r2.roe > r1.roe
  AND r3.roe > r2.roe
  AND r1.roe IS NOT NULL
ORDER BY roe_fy23 DESC;


-- Q09 — Sector distribution of NIFTY100 (by company count and market cap)
-- -------------------------------------------------------------------------
-- Just a composition check. If IT or Banking alone is >40% of market cap,
-- that's normal for NIFTY100 — but useful context for any sector-relative analysis.

SELECT
    c.sector,
    COUNT(*)                                    AS company_count,
    ROUND(SUM(c.market_cap_cr) / 1000.0, 0)    AS total_mktcap_kcr,
    ROUND(AVG(c.market_cap_cr) / 1000.0, 1)    AS avg_mktcap_kcr,
    ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 1) AS pct_of_index
FROM companies c
WHERE c.active_flag = 1
GROUP BY c.sector
ORDER BY total_mktcap_kcr DESC;


-- Q10 — Data completeness matrix per company
-- -------------------------------------------
-- Shows which companies have data in each of the 5 financial tables.
-- Useful for identifying where we have partial data before any analysis.
-- A '1' means at least one row exists; '0' means no data at all.

SELECT
    co.ticker,
    co.company_name,
    MAX(CASE WHEN pl.ticker IS NOT NULL THEN 1 ELSE 0 END) AS has_pl,
    MAX(CASE WHEN bs.ticker IS NOT NULL THEN 1 ELSE 0 END) AS has_bs,
    MAX(CASE WHEN cf.ticker IS NOT NULL THEN 1 ELSE 0 END) AS has_cf,
    MAX(CASE WHEN fr.ticker IS NOT NULL THEN 1 ELSE 0 END) AS has_ratios,
    MAX(CASE WHEN sp.ticker IS NOT NULL THEN 1 ELSE 0 END) AS has_prices
FROM companies co
LEFT JOIN profitandloss  pl ON co.ticker = pl.ticker
LEFT JOIN balancesheet   bs ON co.ticker = bs.ticker
LEFT JOIN cashflow       cf ON co.ticker = cf.ticker
LEFT JOIN financial_ratios fr ON co.ticker = fr.ticker
LEFT JOIN stock_prices   sp ON co.ticker = sp.ticker
GROUP BY co.ticker, co.company_name
ORDER BY (has_pl + has_bs + has_cf + has_ratios + has_prices) ASC, co.ticker;

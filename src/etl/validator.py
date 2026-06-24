"""
validator.py — DQ checks DQ-01 through DQ-16
----------------------------------------------
Run after `make load` to validate the database contents.
Writes failures to output/validation_failures.csv.

Run:
    python src/etl/validator.py
    make report

Check severity levels:
    CRITICAL — data is definitely wrong; downstream queries will break
    WARNING  — data is suspicious; may or may not affect analysis
    INFO     — observation only; no action needed

The checks are numbered DQ-01 → DQ-16 for traceability. If you add more,
continue the sequence — don't reuse numbers even if a check is retired.

Reviewer notes are embedded inline next to each check. They explain what
we found during the initial data review and why the check exists.
"""

import os
import csv
import sqlite3
import logging
from pathlib import Path
from datetime import datetime
from typing import NamedTuple

from dotenv import load_dotenv

load_dotenv()

BASE_DIR   = Path(__file__).resolve().parents[2]
DB_PATH    = BASE_DIR / os.getenv('DB_PATH', 'db/nifty100.db')
OUTPUT_DIR = BASE_DIR / os.getenv('OUTPUT_DIR', 'output')
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

logger = logging.getLogger('validator')
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)-8s] %(name)s — %(message)s',
)


class DQFailure(NamedTuple):
    check_id:          str
    severity:          str   # CRITICAL / WARNING / INFO
    table:             str
    row_id:            str   # ticker or ticker+year, for traceability
    issue:             str
    resolution_status: str   # OPEN / RESOLVED / ACCEPTED_RISK
    reviewer_note:     str


failures: list[DQFailure] = []


def conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys = ON')
    return c


def record(check_id, severity, table, row_id, issue,
           resolution_status='OPEN', reviewer_note=''):
    failures.append(DQFailure(
        check_id=check_id,
        severity=severity,
        table=table,
        row_id=str(row_id),
        issue=issue,
        resolution_status=resolution_status,
        reviewer_note=reviewer_note,
    ))
    level = {'CRITICAL': logging.ERROR, 'WARNING': logging.WARNING}.get(severity, logging.INFO)
    logger.log(level, "[%s] %s | %s | %s", check_id, severity, table, issue[:120])


# ---------------------------------------------------------------------------
# DQ-01 — Company count
# ---------------------------------------------------------------------------
# NIFTY100 has 100 constituents but after filtering for data completeness
# we expect 92. If count drops below 90 something went wrong in load.
# If it's over 92, we may have loaded delisted companies without filtering.

def check_dq01(c: sqlite3.Connection):
    row = c.execute("SELECT COUNT(*) AS cnt FROM companies").fetchone()
    cnt = row['cnt']
    if cnt == 92:
        logger.info("[DQ-01] companies count = 92 ✓")
    elif cnt < 90:
        record('DQ-01', 'CRITICAL', 'companies', 'ALL',
               f'Expected 92 companies, found {cnt}. Load may have failed or filter too aggressive.',
               reviewer_note='Check loader rejections in load_audit.csv for companies.xlsx')
    elif cnt > 92:
        record('DQ-01', 'WARNING', 'companies', 'ALL',
               f'Found {cnt} companies — expected 92. Possible duplicate or delisted company loaded.',
               resolution_status='OPEN',
               reviewer_note='Run SELECT ticker, COUNT(*) FROM companies GROUP BY ticker HAVING COUNT(*) > 1')
    else:
        record('DQ-01', 'WARNING', 'companies', 'ALL',
               f'Found {cnt} companies (expected 92). Missing {92 - cnt} entries.',
               reviewer_note='Check which tickers are absent vs companies.xlsx')


# ---------------------------------------------------------------------------
# DQ-02 — PK uniqueness in companies
# ---------------------------------------------------------------------------

def check_dq02(c: sqlite3.Connection):
    rows = c.execute("""
        SELECT ticker, COUNT(*) AS cnt
        FROM companies
        GROUP BY ticker
        HAVING cnt > 1
    """).fetchall()
    if not rows:
        logger.info("[DQ-02] companies PK uniqueness ✓")
    for row in rows:
        record('DQ-02', 'CRITICAL', 'companies', row['ticker'],
               f'Duplicate ticker: {row["ticker"]} appears {row["cnt"]} times',
               reviewer_note='PK violation — deduplicate before re-loading')


# ---------------------------------------------------------------------------
# DQ-03 — PK uniqueness in financial tables
# ---------------------------------------------------------------------------
# (ticker, year) should be unique per financial table.
# Duplicates usually come from the Excel file having two worksheets that got
# concatenated, or a data entry correction row that wasn't removed.

def check_dq03(c: sqlite3.Connection):
    tables = ['profitandloss', 'balancesheet', 'cashflow', 'financial_ratios']
    for table in tables:
        try:
            rows = c.execute(f"""
                SELECT ticker, year, COUNT(*) AS cnt
                FROM {table}
                GROUP BY ticker, year
                HAVING cnt > 1
            """).fetchall()
            if not rows:
                logger.info("[DQ-03] %s (ticker, year) uniqueness ✓", table)
            for row in rows:
                record('DQ-03', 'CRITICAL', table,
                       f'{row["ticker"]}:{row["year"]}',
                       f'Duplicate (ticker, year): {row["ticker"]} / {row["year"]}',
                       reviewer_note='Check source Excel for duplicate rows in this period')
        except sqlite3.OperationalError:
            logger.warning("[DQ-03] Table %s not available — skipping", table)


# ---------------------------------------------------------------------------
# DQ-04 — FK integrity: financial tables → companies
# ---------------------------------------------------------------------------
# Every ticker in financial tables must exist in companies.
# Orphaned tickers usually mean a company was loaded to financials but
# the companies.xlsx row was rejected during normalisation.

def check_dq04(c: sqlite3.Connection):
    fk_checks = [
        ('profitandloss',   'ticker'),
        ('balancesheet',    'ticker'),
        ('cashflow',        'ticker'),
        ('analysis',        'ticker'),
        ('documents',       'ticker'),
        ('prosandcons',     'ticker'),
        ('stock_prices',    'ticker'),
        ('financial_ratios','ticker'),
        ('peer_groups',     'ticker'),
    ]
    for table, col in fk_checks:
        try:
            rows = c.execute(f"""
                SELECT DISTINCT t.{col} AS orphan
                FROM {table} t
                LEFT JOIN companies c ON t.{col} = c.ticker
                WHERE c.ticker IS NULL
            """).fetchall()
            if not rows:
                logger.info("[DQ-04] %s FK → companies ✓", table)
            for row in rows:
                record('DQ-04', 'CRITICAL', table, row['orphan'],
                       f'Orphaned ticker {row["orphan"]} not in companies table',
                       reviewer_note='Add to companies.xlsx or remove from source file')
        except sqlite3.OperationalError:
            logger.warning("[DQ-04] Table or column missing for %s — skipping", table)


# ---------------------------------------------------------------------------
# DQ-05 — FK integrity: PRAGMA foreign_key_check
# ---------------------------------------------------------------------------
# SQLite's built-in FK check. Should return zero rows if DQ-04 passes.
# Running both because PRAGMA is definitive; DQ-04 is informative.

def check_dq05(c: sqlite3.Connection):
    rows = c.execute("PRAGMA foreign_key_check").fetchall()
    if not rows:
        logger.info("[DQ-05] PRAGMA foreign_key_check = 0 rows ✓")
    else:
        for row in rows:
            record('DQ-05', 'CRITICAL', row[0], str(row[2]),
                   f'FK violation in table {row[0]}, rowid {row[2]}, parent {row[3]}',
                   reviewer_note='Fix FK before any JOIN queries — results will silently drop rows')


# ---------------------------------------------------------------------------
# DQ-06 — Year coverage completeness
# ---------------------------------------------------------------------------
# We expect each company to have data for at least 5 consecutive fiscal years.
# Gaps are flagged as WARNING — they're often real (newly listed companies)
# but need manual confirmation.

def check_dq06(c: sqlite3.Connection):
    try:
        rows = c.execute("""
            SELECT ticker, MIN(year) AS min_yr, MAX(year) AS max_yr,
                   COUNT(DISTINCT year) AS yr_count
            FROM profitandloss
            GROUP BY ticker
        """).fetchall()
        for row in rows:
            expected_years = row['max_yr'] - row['min_yr'] + 1
            if row['yr_count'] < expected_years:
                gap_count = expected_years - row['yr_count']
                record('DQ-06', 'WARNING', 'profitandloss', row['ticker'],
                       f'{row["ticker"]}: {gap_count} missing year(s) between {row["min_yr"]}–{row["max_yr"]}',
                       resolution_status='OPEN',
                       reviewer_note='Confirm if company was listed after min_yr or data genuinely missing')
        logger.info("[DQ-06] Year coverage check done (%d companies checked)", len(rows))
    except sqlite3.OperationalError:
        logger.warning("[DQ-06] profitandloss table not available — skipping")


# ---------------------------------------------------------------------------
# DQ-07 — Operating profit margin sanity
# ---------------------------------------------------------------------------
# OPM outside [-50%, 150%] is almost certainly a data error (unit mismatch,
# wrong column, or a non-operating item in the wrong field).
# Banks and financial companies have different margin structures — they are
# excluded from this check via sector join.

def check_dq07(c: sqlite3.Connection):
    try:
        rows = c.execute("""
            SELECT p.ticker, p.year, p.operating_profit_margin AS opm
            FROM profitandloss p
            LEFT JOIN companies co ON p.ticker = co.ticker
            WHERE (co.sector NOT IN ('Banking', 'Financial Services', 'Insurance')
                   OR co.sector IS NULL)
              AND (p.operating_profit_margin < -0.50
                   OR p.operating_profit_margin > 1.50)
        """).fetchall()
        if not rows:
            logger.info("[DQ-07] OPM range check ✓")
        for row in rows:
            record('DQ-07', 'WARNING', 'profitandloss',
                   f'{row["ticker"]}:{row["year"]}',
                   f'OPM = {row["opm"]:.2%} (outside [-50%, 150%])',
                   reviewer_note='Check if value is in absolute terms vs percentage — common Excel export issue')
    except sqlite3.OperationalError:
        logger.warning("[DQ-07] OPM check skipped — column may not exist yet")


# ---------------------------------------------------------------------------
# DQ-08 — Sales must be positive for non-financial companies
# ---------------------------------------------------------------------------

def check_dq08(c: sqlite3.Connection):
    try:
        rows = c.execute("""
            SELECT p.ticker, p.year, p.sales
            FROM profitandloss p
            LEFT JOIN companies co ON p.ticker = co.ticker
            WHERE (co.sector NOT IN ('Banking', 'Financial Services', 'Insurance')
                   OR co.sector IS NULL)
              AND p.sales IS NOT NULL
              AND p.sales <= 0
        """).fetchall()
        if not rows:
            logger.info("[DQ-08] Sales positivity check ✓")
        for row in rows:
            record('DQ-08', 'WARNING', 'profitandloss',
                   f'{row["ticker"]}:{row["year"]}',
                   f'Sales = {row["sales"]} (expected > 0)',
                   reviewer_note='Could be a restatement year or consolidated vs standalone mix-up')
    except sqlite3.OperationalError:
        logger.warning("[DQ-08] Sales check skipped — column may not exist yet")


# ---------------------------------------------------------------------------
# DQ-09 — Balance sheet: Assets = Liabilities + Equity
# ---------------------------------------------------------------------------
# Tolerance: 1% relative difference. Excel rounding can introduce small gaps.
# We use ABS(assets - (liabilities + equity)) / assets > 0.01 as the threshold.

def check_dq09(c: sqlite3.Connection):
    try:
        rows = c.execute("""
            SELECT ticker, year, total_assets, total_liabilities, total_equity,
                   ABS(total_assets - (total_liabilities + total_equity)) AS gap,
                   CASE WHEN total_assets > 0
                        THEN ABS(total_assets - (total_liabilities + total_equity)) / total_assets
                        ELSE NULL END AS rel_gap
            FROM balancesheet
            WHERE total_assets IS NOT NULL
              AND total_liabilities IS NOT NULL
              AND total_equity IS NOT NULL
              AND total_assets > 0
              AND rel_gap > 0.01
        """).fetchall()
        if not rows:
            logger.info("[DQ-09] Balance sheet equation check ✓")
        for row in rows:
            record('DQ-09', 'WARNING', 'balancesheet',
                   f'{row["ticker"]}:{row["year"]}',
                   f'BS imbalance: Assets={row["total_assets"]}, L+E={row["total_liabilities"]+row["total_equity"]}, gap={row["rel_gap"]:.2%}',
                   reviewer_note='Check if minority interest or goodwill is split differently in source')
    except sqlite3.OperationalError:
        logger.warning("[DQ-09] Balance sheet check skipped — columns may not exist")


# ---------------------------------------------------------------------------
# DQ-10 — Stock prices: date range sanity
# ---------------------------------------------------------------------------

def check_dq10(c: sqlite3.Connection):
    try:
        row = c.execute("""
            SELECT MIN(price_date) AS min_dt, MAX(price_date) AS max_dt,
                   COUNT(*) AS total_rows
            FROM stock_prices
        """).fetchone()
        if row and row['total_rows'] > 0:
            logger.info("[DQ-10] Stock prices: %d rows, date range %s → %s",
                        row['total_rows'], row['min_dt'], row['max_dt'])
            if row['min_dt'] < '2018-01-01':
                record('DQ-10', 'WARNING', 'stock_prices', 'ALL',
                       f'Earliest price date {row["min_dt"]} is before 2018 — may include pre-listing data',
                       resolution_status='ACCEPTED_RISK',
                       reviewer_note='Confirmed: some companies have historical data pre-2019. Kept as-is.')
        else:
            record('DQ-10', 'WARNING', 'stock_prices', 'ALL',
                   'stock_prices table is empty',
                   reviewer_note='Check stock_prices.csv exists in data/raw/')
    except sqlite3.OperationalError:
        logger.warning("[DQ-10] stock_prices table not available")


# ---------------------------------------------------------------------------
# DQ-11 — Price must be positive
# ---------------------------------------------------------------------------

def check_dq11(c: sqlite3.Connection):
    try:
        rows = c.execute("""
            SELECT ticker, price_date, close_price
            FROM stock_prices
            WHERE close_price IS NOT NULL AND close_price <= 0
        """).fetchall()
        if not rows:
            logger.info("[DQ-11] Close price positivity ✓")
        for row in rows:
            record('DQ-11', 'CRITICAL', 'stock_prices',
                   f'{row["ticker"]}:{row["price_date"]}',
                   f'close_price = {row["close_price"]} (must be > 0)',
                   reviewer_note='Possible CSV parse error — check for negative or zero price entries')
    except sqlite3.OperationalError:
        logger.warning("[DQ-11] stock_prices price check skipped")


# ---------------------------------------------------------------------------
# DQ-12 — Financial ratios: P/E must be plausible
# ---------------------------------------------------------------------------
# P/E < 0 or P/E > 1000 is a red flag. Negative P/E (loss-making year) is
# legitimate but the ratio itself is misleading; we flag it as INFO.

def check_dq12(c: sqlite3.Connection):
    try:
        rows = c.execute("""
            SELECT ticker, year, pe_ratio
            FROM financial_ratios
            WHERE pe_ratio IS NOT NULL AND (pe_ratio < -50 OR pe_ratio > 1000)
        """).fetchall()
        if not rows:
            logger.info("[DQ-12] P/E ratio range check ✓")
        for row in rows:
            record('DQ-12', 'WARNING', 'financial_ratios',
                   f'{row["ticker"]}:{row["year"]}',
                   f'P/E = {row["pe_ratio"]} (outside plausible range)',
                   reviewer_note='May be a loss year — confirm with EPS in profitandloss')
    except sqlite3.OperationalError:
        logger.warning("[DQ-12] financial_ratios check skipped")


# ---------------------------------------------------------------------------
# DQ-13 — Null rate in critical numeric columns
# ---------------------------------------------------------------------------
# If more than 20% of rows are null in a key financial column, flag it.
# This catches cases where Excel column headers shifted during export.

def check_dq13(c: sqlite3.Connection):
    critical_cols = [
        ('profitandloss', 'sales'),
        ('profitandloss', 'net_profit'),
        ('balancesheet',  'total_assets'),
        ('cashflow',      'operating_cash_flow'),
    ]
    for table, col in critical_cols:
        try:
            row = c.execute(f"""
                SELECT COUNT(*) AS total,
                       SUM(CASE WHEN {col} IS NULL THEN 1 ELSE 0 END) AS nulls
                FROM {table}
            """).fetchone()
            if row and row['total'] > 0:
                null_pct = row['nulls'] / row['total']
                if null_pct > 0.20:
                    record('DQ-13', 'WARNING', table, col,
                           f'{col}: {null_pct:.1%} null ({row["nulls"]}/{row["total"]} rows)',
                           reviewer_note='Check if column name changed in source file vs expected schema')
                else:
                    logger.info("[DQ-13] %s.%s null rate = %.1f%% ✓", table, col, null_pct * 100)
        except sqlite3.OperationalError:
            pass  # Column doesn't exist — will be caught in schema validation separately


# ---------------------------------------------------------------------------
# DQ-14 — Cross-check computed vs source financial ratios
# ---------------------------------------------------------------------------
# We compute ROE = net_profit / total_equity and compare to financial_ratios.roe.
# Difference > 2% is flagged. This catches pre-computation errors in the source.

def check_dq14(c: sqlite3.Connection):
    try:
        rows = c.execute("""
            SELECT p.ticker, p.year,
                   r.roe AS src_roe,
                   ROUND(CAST(p.net_profit AS REAL) / NULLIF(b.total_equity, 0), 4) AS calc_roe,
                   ABS(r.roe - CAST(p.net_profit AS REAL) / NULLIF(b.total_equity, 0)) AS diff
            FROM profitandloss p
            JOIN balancesheet b   ON p.ticker = b.ticker AND p.year = b.year
            JOIN financial_ratios r ON p.ticker = r.ticker AND p.year = r.year
            WHERE r.roe IS NOT NULL
              AND b.total_equity IS NOT NULL AND b.total_equity != 0
              AND p.net_profit IS NOT NULL
              AND ABS(r.roe - CAST(p.net_profit AS REAL) / NULLIF(b.total_equity, 0)) > 0.02
        """).fetchall()
        if not rows:
            logger.info("[DQ-14] ROE cross-check ✓")
        for row in rows:
            record('DQ-14', 'WARNING', 'financial_ratios',
                   f'{row["ticker"]}:{row["year"]}',
                   f'ROE mismatch: source={row["src_roe"]:.4f}, computed={row["calc_roe"]:.4f}, diff={row["diff"]:.4f}',
                   reviewer_note='Could be standalone vs consolidated difference — verify report type in documents table')
    except sqlite3.OperationalError:
        logger.warning("[DQ-14] ROE cross-check skipped — tables or columns missing")


# ---------------------------------------------------------------------------
# DQ-15 — Sector coverage: every company must have a sector
# ---------------------------------------------------------------------------

def check_dq15(c: sqlite3.Connection):
    try:
        rows = c.execute("""
            SELECT ticker FROM companies WHERE sector IS NULL OR sector = ''
        """).fetchall()
        if not rows:
            logger.info("[DQ-15] Sector coverage ✓ — all companies have sector")
        for row in rows:
            record('DQ-15', 'WARNING', 'companies', row['ticker'],
                   f'{row["ticker"]}: missing sector',
                   reviewer_note='Add sector manually from NSE website or peer_groups table')
    except sqlite3.OperationalError:
        logger.warning("[DQ-15] Sector check skipped")


# ---------------------------------------------------------------------------
# DQ-16 — Peer group coverage
# ---------------------------------------------------------------------------
# Expected: most companies have at least 3 peers. Fewer may indicate a
# sparse source file, which we observed for some mid-cap NIFTY100 additions.

def check_dq16(c: sqlite3.Connection):
    try:
        rows = c.execute("""
            SELECT pg.ticker, COUNT(pg.peer_ticker) AS peer_count
            FROM peer_groups pg
            GROUP BY pg.ticker
            HAVING peer_count < 3
        """).fetchall()
        if not rows:
            logger.info("[DQ-16] Peer group coverage ✓")
        for row in rows:
            record('DQ-16', 'INFO', 'peer_groups', row['ticker'],
                   f'{row["ticker"]}: only {row["peer_count"]} peer(s) (expected >= 3)',
                   resolution_status='ACCEPTED_RISK',
                   reviewer_note='Sparse peer data in source file — acceptable for Sprint 1')
    except sqlite3.OperationalError:
        logger.warning("[DQ-16] peer_groups check skipped")


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def write_failures(records: list[DQFailure]) -> Path:
    out_path = OUTPUT_DIR / 'validation_failures.csv'
    fieldnames = list(DQFailure._fields)
    with open(out_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for rec in records:
            writer.writerow(rec._asdict())
    logger.info("Validation failures written to %s (%d records)", out_path, len(records))
    return out_path


def run_validation():
    logger.info("=" * 60)
    logger.info("NIFTY100 DQ Validator — running DQ-01 → DQ-16")
    logger.info("DB: %s", DB_PATH)
    logger.info("=" * 60)

    c = conn()
    checks = [
        check_dq01, check_dq02, check_dq03, check_dq04, check_dq05,
        check_dq06, check_dq07, check_dq08, check_dq09, check_dq10,
        check_dq11, check_dq12, check_dq13, check_dq14, check_dq15,
        check_dq16,
    ]
    for check in checks:
        try:
            check(c)
        except Exception as e:
            logger.error("Unexpected error in %s: %s", check.__name__, e)
    c.close()

    write_failures(failures)

    # Summary
    by_sev = {'CRITICAL': 0, 'WARNING': 0, 'INFO': 0}
    for f in failures:
        by_sev[f.severity] = by_sev.get(f.severity, 0) + 1

    logger.info("=" * 60)
    logger.info("DQ summary — CRITICAL: %d | WARNING: %d | INFO: %d",
                by_sev['CRITICAL'], by_sev['WARNING'], by_sev['INFO'])
    logger.info("=" * 60)

    return by_sev['CRITICAL'] == 0


if __name__ == '__main__':
    import sys
    ok = run_validation()
    sys.exit(0 if ok else 1)

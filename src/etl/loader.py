"""
loader.py — NIFTY100 ETL main entry point
------------------------------------------
Reads all 12 source files from data/raw/, normalises and validates each row,
then bulk-inserts into nifty100.db. Writes a load_audit.csv at the end.

Run directly:
    python src/etl/loader.py

Or via Make:
    make load

Design decisions:
- pandas for reading Excel/CSV (openpyxl engine for .xlsx)
- sqlite3 for DB writes — no ORM overhead for this scale
- Per-file transaction: a failure in one file doesn't roll back others
- REJECT_ON_CRITICAL env flag controls whether a CRITICAL DQ issue aborts load
- Column name matching is heuristic: we lowercase + strip + check membership.
  This handles the Excel files where some sheets have trailing spaces or mixed
  case headers. See _resolve_column() for details.
"""

import os
import sys
import csv
import sqlite3
import logging
from pathlib import Path
from datetime import datetime
from typing import Optional

import pandas as pd
from dotenv import load_dotenv

from normaliser import normalize_year, normalize_ticker

load_dotenv()

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

BASE_DIR        = Path(__file__).resolve().parents[2]
RAW_DIR         = BASE_DIR / os.getenv('DATA_RAW_DIR', 'data/raw')
DB_PATH         = BASE_DIR / os.getenv('DB_PATH', 'db/nifty100.db')
OUTPUT_DIR      = BASE_DIR / os.getenv('OUTPUT_DIR', 'output')
LOG_LEVEL       = os.getenv('LOG_LEVEL', 'INFO')
REJECT_CRITICAL = os.getenv('REJECT_ON_CRITICAL', 'false').lower() == 'true'

# Logger — handlers added lazily in _setup_logging() so importing this
# module during pytest collection doesn't create files or block.
logger = logging.getLogger('loader')


def _setup_logging() -> None:
    """Initialise file + stream logging handlers. Called only from run_etl()."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    log_file = OUTPUT_DIR / 'pipeline.log'
    if not logger.handlers:  # avoid duplicate handlers on repeated calls
        logging.basicConfig(
            level=getattr(logging, LOG_LEVEL, logging.INFO),
            format='%(asctime)s [%(levelname)-8s] %(name)s — %(message)s',
            handlers=[
                logging.FileHandler(log_file, encoding='utf-8'),
                logging.StreamHandler(sys.stdout),
            ]
        )

# ---------------------------------------------------------------------------
# Source file manifest
# ---------------------------------------------------------------------------
# Each entry describes how to read a source file and map it to a DB table.
# 'key_cols' are used for deduplication checks before insert.

SOURCE_FILES = [
    # --- Core ---
    {
        'file':       'companies.xlsx',
        'table':      'companies',
        'sheet':      0,
        'key_cols':   ['ticker'],
        'year_col':   None,
        'ticker_col': 'ticker',
        'type':       'core',
    },
    {
        'file':       'profit_and_loss.xlsx',
        'table':      'profitandloss',
        'sheet':      0,
        'key_cols':   ['ticker', 'year'],
        'year_col':   'year',
        'ticker_col': 'ticker',
        'type':       'core',
    },
    {
        'file':       'balance_sheet.xlsx',
        'table':      'balancesheet',
        'sheet':      0,
        'key_cols':   ['ticker', 'year'],
        'year_col':   'year',
        'ticker_col': 'ticker',
        'type':       'core',
    },
    {
        'file':       'cash_flow.xlsx',
        'table':      'cashflow',
        'sheet':      0,
        'key_cols':   ['ticker', 'year'],
        'year_col':   'year',
        'ticker_col': 'ticker',
        'type':       'core',
    },
    {
        'file':       'analysis.xlsx',
        'table':      'analysis',
        'sheet':      0,
        'key_cols':   ['ticker', 'year'],
        'year_col':   'year',
        'ticker_col': 'ticker',
        'type':       'core',
    },
    {
        'file':       'documents.xlsx',
        'table':      'documents',
        'sheet':      0,
        'key_cols':   ['ticker'],
        'year_col':   None,
        'ticker_col': 'ticker',
        'type':       'core',
    },
    {
        'file':       'pros_and_cons.xlsx',
        'table':      'prosandcons',
        'sheet':      0,
        'key_cols':   ['ticker', 'point_type'],
        'year_col':   None,
        'ticker_col': 'ticker',
        'type':       'core',
    },
    # --- Supplementary ---
    {
        'file':       'sectors.xlsx',
        'table':      'sectors',
        'sheet':      0,
        'key_cols':   ['sector_name'],
        'year_col':   None,
        'ticker_col': None,
        'type':       'supplementary',
    },
    {
        'file':       'stock_prices.csv',
        'table':      'stock_prices',
        'sheet':      None,  # CSV — no sheet
        'key_cols':   ['ticker', 'price_date'],
        'year_col':   None,
        'ticker_col': 'ticker',
        'type':       'supplementary',
    },
    {
        'file':       'financial_ratios.xlsx',
        'table':      'financial_ratios',
        'sheet':      0,
        'key_cols':   ['ticker', 'year'],
        'year_col':   'year',
        'ticker_col': 'ticker',
        'type':       'supplementary',
    },
    {
        'file':       'peer_groups.xlsx',
        'table':      'peer_groups',
        'sheet':      0,
        'key_cols':   ['ticker'],
        'year_col':   None,
        'ticker_col': 'ticker',
        'type':       'supplementary',
    },
    {
        'file':       'nifty100_index.xlsx',
        'table':      None,  # Reference only — not loaded to DB
        'sheet':      0,
        'key_cols':   [],
        'year_col':   None,
        'ticker_col': None,
        'type':       'reference',
    },
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute('PRAGMA foreign_keys = ON')
    conn.execute('PRAGMA journal_mode = WAL')
    return conn


def read_source(spec: dict) -> Optional[pd.DataFrame]:
    """Read Excel or CSV source file. Returns None if file not found."""
    path = RAW_DIR / spec['file']
    if not path.exists():
        logger.warning("Source file not found: %s — skipping", path)
        return None

    try:
        if spec['file'].endswith('.csv'):
            df = pd.read_csv(path, encoding='utf-8-sig', low_memory=False)
        else:
            sheet = spec['sheet'] if spec['sheet'] is not None else 0
            df = pd.read_excel(path, sheet_name=sheet, engine='openpyxl')

        # Normalise column names immediately: lowercase, strip, replace spaces
        df.columns = [str(c).strip().lower().replace(' ', '_') for c in df.columns]
        logger.info("Read %s: %d rows, %d columns", spec['file'], len(df), len(df.columns))
        return df

    except Exception as e:
        logger.error("Failed to read %s: %s", spec['file'], e)
        return None


def _resolve_column(df: pd.DataFrame, candidates: list[str]) -> Optional[str]:
    """
    Return the first column name from df that matches any candidate (case-insensitive).
    Used to handle inconsistent header names across source files.
    """
    df_cols_lower = {c.lower(): c for c in df.columns}
    for candidate in candidates:
        if candidate.lower() in df_cols_lower:
            return df_cols_lower[candidate.lower()]
    return None


def normalise_dataframe(df: pd.DataFrame, spec: dict) -> pd.DataFrame:
    """Apply normalisation to ticker and year columns in-place."""
    ticker_col = spec.get('ticker_col')
    year_col   = spec.get('year_col')

    if ticker_col:
        actual = _resolve_column(df, [ticker_col, 'symbol', 'scrip', 'company_ticker'])
        if actual:
            df[actual] = df[actual].apply(normalize_ticker)
            # Rename to canonical name
            if actual != 'ticker':
                df.rename(columns={actual: 'ticker'}, inplace=True)
        else:
            logger.warning("[%s] ticker column not found", spec['file'])

    if year_col:
        actual = _resolve_column(df, [year_col, 'fiscal_year', 'fy', 'period'])
        if actual:
            df[actual] = df[actual].apply(normalize_year)
            if actual != 'year':
                df.rename(columns={actual: 'year'}, inplace=True)
        else:
            logger.warning("[%s] year column not found", spec['file'])

    return df


def count_rejections(df: pd.DataFrame, spec: dict) -> tuple[int, int]:
    """
    Return (rejected_count, warning_count) based on None values in key columns.
    Rows with None in any key column are rejected before insert.
    """
    rejected = 0
    warned   = 0
    key_cols = [c for c in spec['key_cols'] if c in df.columns]
    for _, row in df.iterrows():
        null_keys = [c for c in key_cols if pd.isna(row.get(c)) or row.get(c) is None]
        if null_keys:
            rejected += 1
    return rejected, warned


def load_table(conn: sqlite3.Connection, df: pd.DataFrame, table: str, key_cols: list) -> tuple[int, int]:
    """
    Insert DataFrame rows into table. Returns (inserted, skipped).
    Uses INSERT OR IGNORE to handle duplicates gracefully.
    Rows with None in any key column are dropped before insert.
    """
    if df.empty:
        return 0, 0

    # Drop rows with null key columns
    valid_keys = [c for c in key_cols if c in df.columns]
    before = len(df)
    if valid_keys:
        df = df.dropna(subset=valid_keys)
    skipped = before - len(df)

    if df.empty:
        return 0, skipped

    # Get actual columns in the target table
    cursor = conn.execute(f"PRAGMA table_info({table})")
    table_cols = {row[1] for row in cursor.fetchall()}
    df_cols    = [c for c in df.columns if c in table_cols]

    if not df_cols:
        logger.error("No matching columns for table %s. DataFrame cols: %s", table, list(df.columns))
        return 0, before

    df_to_insert = df[df_cols]

    placeholders = ', '.join(['?'] * len(df_cols))
    col_names    = ', '.join(df_cols)
    sql = f"INSERT OR IGNORE INTO {table} ({col_names}) VALUES ({placeholders})"

    try:
        with conn:
            conn.executemany(sql, df_to_insert.itertuples(index=False, name=None))
        inserted = len(df_to_insert)
        logger.info("Inserted %d rows into %s (%d skipped/duplicate)", inserted, table, skipped)
        return inserted, skipped
    except sqlite3.Error as e:
        logger.error("DB insert failed for table %s: %s", table, e)
        return 0, before


# ---------------------------------------------------------------------------
# Audit trail
# ---------------------------------------------------------------------------

AuditRecord = dict  # simple dict — no dataclass overhead for this size


def write_audit(records: list[AuditRecord]) -> Path:
    audit_path = OUTPUT_DIR / 'load_audit.csv'
    fieldnames = [
        'file', 'table', 'type', 'rows_read', 'rows_inserted',
        'rows_rejected', 'rows_skipped', 'status', 'notes', 'loaded_at'
    ]
    with open(audit_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for rec in records:
            writer.writerow({k: rec.get(k, '') for k in fieldnames})
    logger.info("Load audit written to %s", audit_path)
    return audit_path


# ---------------------------------------------------------------------------
# Main ETL
# ---------------------------------------------------------------------------

def run_etl():
    _setup_logging()
    logger.info("=" * 60)
    logger.info("NIFTY100 ETL — starting load")
    logger.info("DB: %s", DB_PATH)
    logger.info("Source dir: %s", RAW_DIR)
    logger.info("=" * 60)

    conn = get_connection()
    audit_records = []
    total_inserted = 0
    critical_failures = []

    for spec in SOURCE_FILES:
        file_name = spec['file']
        table     = spec['table']
        f_type    = spec['type']

        logger.info("--- Processing: %s → %s ---", file_name, table or '(reference only)')

        record: AuditRecord = {
            'file':          file_name,
            'table':         table or '—',
            'type':          f_type,
            'rows_read':     0,
            'rows_inserted': 0,
            'rows_rejected': 0,
            'rows_skipped':  0,
            'status':        'SKIPPED',
            'notes':         '',
            'loaded_at':     datetime.now().isoformat(timespec='seconds'),
        }

        # Reference-only files
        if table is None:
            record['notes'] = 'Reference file — not loaded to DB'
            audit_records.append(record)
            continue

        df = read_source(spec)

        if df is None:
            record['status'] = 'FILE_NOT_FOUND'
            record['notes']  = 'Source file missing from data/raw/'
            audit_records.append(record)
            logger.warning("AUDIT: %s — FILE_NOT_FOUND", file_name)
            continue

        record['rows_read'] = len(df)

        df = normalise_dataframe(df, spec)
        rejected, warned = count_rejections(df, spec)
        record['rows_rejected'] = rejected

        inserted, skipped = load_table(conn, df, table, spec['key_cols'])
        record['rows_inserted'] = inserted
        record['rows_skipped']  = skipped

        # Determine status
        if inserted == 0 and record['rows_read'] > 0:
            record['status'] = 'CRITICAL'
            record['notes']  = 'Zero rows inserted — check column mapping'
            critical_failures.append(file_name)
            logger.error("AUDIT CRITICAL: %s — zero rows inserted", file_name)
        elif rejected > 0:
            record['status'] = 'WARNING'
            record['notes']  = f'{rejected} rows rejected (null key columns)'
            logger.warning("AUDIT WARNING: %s — %d rejections", file_name, rejected)
        else:
            record['status'] = 'OK'

        total_inserted += inserted
        audit_records.append(record)

    conn.close()

    # Write audit
    write_audit(audit_records)

    # Summary
    logger.info("=" * 60)
    logger.info("ETL complete. Total rows inserted: %d", total_inserted)
    if critical_failures:
        logger.error("CRITICAL failures: %s", critical_failures)
        if REJECT_CRITICAL:
            sys.exit(1)
    else:
        logger.info("No CRITICAL failures.")
    logger.info("=" * 60)


if __name__ == '__main__':
    run_etl()

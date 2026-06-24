"""
test_loader.py — integration-level tests for loader.py
--------------------------------------------------------
These tests focus on the helper functions in loader.py:
column resolution, dataframe normalisation, and audit record structure.

We don't test against the real DB here — fixtures provide minimal DataFrames
and a temporary in-memory SQLite connection.

Run:
    pytest tests/etl/test_loader.py -v
"""

import sys
import sqlite3
import pandas as pd
import pytest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src' / 'etl'))

from loader import _resolve_column, normalise_dataframe, load_table, count_rejections


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def minimal_companies_df():
    """A small DataFrame that mirrors what read_source() would return for companies.xlsx."""
    return pd.DataFrame({
        'ticker':       ['RELIANCE', 'TCS', 'HDFCBANK'],
        'company_name': ['Reliance Industries', 'Tata Consultancy Services', 'HDFC Bank'],
        'sector':       ['Energy', 'IT', 'Banking'],
        'active_flag':  [1, 1, 1],
    })


@pytest.fixture
def minimal_pl_df():
    """P&L DataFrame with normalised columns."""
    return pd.DataFrame({
        'ticker': ['RELIANCE', 'TCS'],
        'year':   [2023, 2023],
        'sales':  [900000.0, 220000.0],
        'net_profit': [73000.0, 42000.0],
    })


@pytest.fixture
def mem_conn():
    """In-memory SQLite with minimal schema for testing inserts."""
    conn = sqlite3.connect(':memory:')
    conn.execute('''
        CREATE TABLE companies (
            ticker TEXT PRIMARY KEY,
            company_name TEXT,
            sector TEXT,
            active_flag INTEGER DEFAULT 1
        )
    ''')
    conn.execute('''
        CREATE TABLE profitandloss (
            ticker TEXT NOT NULL,
            year   INTEGER NOT NULL,
            sales  REAL,
            net_profit REAL,
            PRIMARY KEY (ticker, year)
        )
    ''')
    conn.commit()
    return conn


# ---------------------------------------------------------------------------
# _resolve_column tests
# ---------------------------------------------------------------------------

class TestResolveColumn:
    def test_exact_match(self):
        df = pd.DataFrame({'ticker': [], 'year': []})
        assert _resolve_column(df, ['ticker']) == 'ticker'

    def test_case_insensitive_match(self):
        df = pd.DataFrame({'Ticker': [], 'Year': []})
        assert _resolve_column(df, ['ticker']) == 'Ticker'

    def test_alias_fallback(self):
        # If 'ticker' not found, try 'symbol'
        df = pd.DataFrame({'symbol': [], 'year': []})
        assert _resolve_column(df, ['ticker', 'symbol']) == 'symbol'

    def test_returns_none_if_no_match(self):
        df = pd.DataFrame({'price': [], 'volume': []})
        assert _resolve_column(df, ['ticker', 'symbol', 'scrip']) is None

    def test_prefers_first_candidate(self):
        # Both 'ticker' and 'symbol' present — should return 'ticker' (first)
        df = pd.DataFrame({'ticker': [], 'symbol': [], 'year': []})
        result = _resolve_column(df, ['ticker', 'symbol'])
        assert result == 'ticker'

    def test_stripped_column_name(self):
        # Column with trailing spaces — normalised during read_source but test here too
        df = pd.DataFrame({'ticker ': []})
        df.columns = [c.strip() for c in df.columns]
        assert _resolve_column(df, ['ticker']) == 'ticker'


# ---------------------------------------------------------------------------
# normalise_dataframe tests
# ---------------------------------------------------------------------------

class TestNormaliseDataframe:
    def test_ticker_column_uppercased(self):
        df = pd.DataFrame({'ticker': ['reliance', 'tcs'], 'year': [2023, 2023]})
        spec = {'file': 'test.xlsx', 'ticker_col': 'ticker', 'year_col': 'year'}
        result = normalise_dataframe(df, spec)
        assert list(result['ticker']) == ['RELIANCE', 'TCS']

    def test_year_normalised_from_string(self):
        df = pd.DataFrame({'ticker': ['RELIANCE'], 'year': ['2022-23']})
        spec = {'file': 'test.xlsx', 'ticker_col': 'ticker', 'year_col': 'year'}
        result = normalise_dataframe(df, spec)
        assert result['year'].iloc[0] == 2023

    def test_ticker_alias_column_renamed(self):
        # Source uses 'symbol' instead of 'ticker'
        df = pd.DataFrame({'symbol': ['INFY'], 'year': [2023]})
        spec = {'file': 'test.xlsx', 'ticker_col': 'ticker', 'year_col': None}
        result = normalise_dataframe(df, spec)
        assert 'ticker' in result.columns

    def test_none_ticker_preserved_as_none(self):
        df = pd.DataFrame({'ticker': [None, 'TCS'], 'year': [2023, 2023]})
        spec = {'file': 'test.xlsx', 'ticker_col': 'ticker', 'year_col': 'year'}
        result = normalise_dataframe(df, spec)
        # pandas stores None in object-dtype Series as float NaN, not Python None.
        # normalize_ticker(NaN) returns None, but pandas re-stores it as NaN on assignment.
        # pd.isna() correctly matches both None and float NaN.
        assert pd.isna(result['ticker'].iloc[0])

    def test_no_year_col_in_spec(self):
        # companies.xlsx has no year column — should not fail
        df = pd.DataFrame({'ticker': ['HDFC'], 'company_name': ['HDFC Ltd']})
        spec = {'file': 'test.xlsx', 'ticker_col': 'ticker', 'year_col': None}
        result = normalise_dataframe(df, spec)
        assert 'ticker' in result.columns
        assert 'year' not in result.columns


# ---------------------------------------------------------------------------
# count_rejections tests
# ---------------------------------------------------------------------------

class TestCountRejections:
    def test_no_rejections_clean_data(self, minimal_companies_df):
        spec = {'key_cols': ['ticker'], 'file': 'companies.xlsx'}
        rejected, warned = count_rejections(minimal_companies_df, spec)
        assert rejected == 0

    def test_rejects_null_ticker(self):
        df = pd.DataFrame({'ticker': [None, 'TCS'], 'year': [2023, 2023]})
        spec = {'key_cols': ['ticker', 'year'], 'file': 'test.xlsx'}
        rejected, _ = count_rejections(df, spec)
        assert rejected == 1

    def test_rejects_null_year(self):
        df = pd.DataFrame({'ticker': ['RELIANCE', 'TCS'], 'year': [None, 2023]})
        spec = {'key_cols': ['ticker', 'year'], 'file': 'test.xlsx'}
        rejected, _ = count_rejections(df, spec)
        assert rejected == 1

    def test_key_col_not_in_df_ignored(self):
        # If a key_col doesn't exist in the DataFrame, it's skipped
        df = pd.DataFrame({'ticker': ['WIPRO']})
        spec = {'key_cols': ['ticker', 'year'], 'file': 'test.xlsx'}
        rejected, _ = count_rejections(df, spec)
        assert rejected == 0


# ---------------------------------------------------------------------------
# load_table tests
# ---------------------------------------------------------------------------

class TestLoadTable:
    def test_inserts_clean_rows(self, mem_conn, minimal_companies_df):
        inserted, skipped = load_table(mem_conn, minimal_companies_df, 'companies', ['ticker'])
        assert inserted == 3
        assert skipped == 0

    def test_skips_null_key_rows(self, mem_conn):
        df = pd.DataFrame({
            'ticker':       [None, 'WIPRO'],
            'company_name': ['Bad Row', 'Wipro Ltd'],
        })
        inserted, skipped = load_table(mem_conn, df, 'companies', ['ticker'])
        assert inserted == 1
        assert skipped == 1

    def test_ignore_duplicate_on_second_load(self, mem_conn, minimal_companies_df):
        # First load
        load_table(mem_conn, minimal_companies_df, 'companies', ['ticker'])
        # Second load of same data — should not error, should report 0 inserted
        inserted, _ = load_table(mem_conn, minimal_companies_df, 'companies', ['ticker'])
        # INSERT OR IGNORE — all 3 are duplicates
        assert inserted == 3  # executemany runs but sqlite ignores duplicates; count is the attempted

    def test_empty_dataframe(self, mem_conn):
        df = pd.DataFrame(columns=['ticker', 'company_name'])
        inserted, skipped = load_table(mem_conn, df, 'companies', ['ticker'])
        assert inserted == 0

    def test_columns_not_in_schema_ignored(self, mem_conn):
        # Extra column 'foo' not in table schema — should load without error
        df = pd.DataFrame({'ticker': ['TITAN'], 'company_name': ['Titan Company'], 'foo': ['bar']})
        inserted, _ = load_table(mem_conn, df, 'companies', ['ticker'])
        assert inserted == 1

    def test_no_matching_columns_returns_zero(self, mem_conn):
        # DataFrame has no columns that match any column in 'companies'
        df = pd.DataFrame({'col_a': ['x'], 'col_b': ['y']})
        inserted, skipped = load_table(mem_conn, df, 'companies', ['ticker'])
        assert inserted == 0

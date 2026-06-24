"""
test_normaliser.py — unit tests for normaliser.py
---------------------------------------------------
35 tests total:
  - 20 for normalize_year()
  - 15 for normalize_ticker()

Run:
    pytest tests/etl/test_normaliser.py -v

Design note on test organisation:
Each group covers a specific input category rather than one test per code path.
That way the test names read like a specification, not an implementation map.
"""

import sys
from pathlib import Path

# Allow import from src/etl without installing as a package
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src' / 'etl'))

import pytest
from normaliser import normalize_year, normalize_ticker


# ===========================================================================
# normalize_year — 20 tests
# ===========================================================================

class TestNormalizeYearHappyPath:
    """Standard inputs that should parse cleanly."""

    def test_range_format_two_digit_end(self):
        # "2022-23" — most common format in Screener/Excel exports
        assert normalize_year("2022-23") == 2023

    def test_range_format_four_digit_end(self):
        assert normalize_year("2022-2023") == 2023

    def test_fy_prefix_four_digit(self):
        assert normalize_year("FY2023") == 2023

    def test_fy_prefix_lowercase(self):
        assert normalize_year("fy2023") == 2023

    def test_fy_prefix_with_space(self):
        assert normalize_year("FY 2023") == 2023

    def test_fy_prefix_two_digit(self):
        # "FY23" → 2023
        assert normalize_year("FY23") == 2023

    def test_plain_four_digit_string(self):
        assert normalize_year("2023") == 2023

    def test_plain_integer(self):
        assert normalize_year(2023) == 2023

    def test_float_from_excel(self):
        # Excel reads integers as 2023.0
        assert normalize_year(2023.0) == 2023

    def test_month_prefix_short(self):
        # "Mar-23" — month labels appear in some quarterly data accidentally
        # included in annual sheets
        assert normalize_year("Mar-23") == 2023

    def test_month_prefix_four_digit(self):
        assert normalize_year("Mar 2023") == 2023

    def test_whitespace_stripped(self):
        assert normalize_year("  2023  ") == 2023

    def test_earliest_valid_year(self):
        assert normalize_year(2000) == 2000

    def test_latest_valid_year(self):
        assert normalize_year(2030) == 2030

    def test_two_digit_ambiguous_modern(self):
        # "23" → 2023 (year <= 29 maps to 2000s)
        assert normalize_year("23") == 2023

    def test_range_century_rollover(self):
        # "1999-00" → 2000, not 1900
        assert normalize_year("1999-00") == 2000


class TestNormalizeYearNullsAndInvalid:
    """Inputs that should return None without raising exceptions."""

    def test_none_input(self):
        assert normalize_year(None) is None

    def test_nan_float(self):
        import math
        assert normalize_year(float('nan')) is None

    def test_empty_string(self):
        assert normalize_year("") is None

    def test_placeholder_string(self):
        # Some Excel cells get "N/A" or "-" when a year row was empty
        for val in ("N/A", "n/a", "nan", "none", "null", "-"):
            assert normalize_year(val) is None, f"Expected None for {val!r}"

    def test_year_below_range(self):
        # 1999 is outside valid range [2000, 2030]
        assert normalize_year(1999) is None

    def test_year_above_range(self):
        assert normalize_year(2031) is None

    def test_garbage_string(self):
        assert normalize_year("abc_xyz") is None


# ===========================================================================
# normalize_ticker — 15 tests
# ===========================================================================

class TestNormalizeTickerHappyPath:
    """Valid tickers in various raw formats."""

    def test_simple_uppercase(self):
        assert normalize_ticker("RELIANCE") == "RELIANCE"

    def test_lowercase_normalized(self):
        assert normalize_ticker("reliance") == "RELIANCE"

    def test_mixed_case(self):
        assert normalize_ticker("Reliance") == "RELIANCE"

    def test_strips_leading_trailing_spaces(self):
        assert normalize_ticker("  INFY  ") == "INFY"

    def test_strips_ns_suffix(self):
        assert normalize_ticker("RELIANCE.NS") == "RELIANCE"

    def test_strips_bo_suffix(self):
        assert normalize_ticker("TCS.BO") == "TCS"

    def test_strips_nse_suffix(self):
        assert normalize_ticker("HDFC.NSE") == "HDFC"

    def test_strips_bse_suffix(self):
        assert normalize_ticker("HDFC.BSE") == "HDFC"

    def test_ampersand_preserved(self):
        # M&M is a valid NSE ticker — don't strip the &
        assert normalize_ticker("M&M") == "M&M"

    def test_hyphenated_ticker(self):
        # BAJAJ-AUTO has a hyphen — valid on NSE
        assert normalize_ticker("BAJAJ-AUTO") == "BAJAJ-AUTO"

    def test_numeric_in_ticker(self):
        # Some tickers have digits: TITAN, 3MINDIA
        assert normalize_ticker("3MINDIA") == "3MINDIA"

    def test_suffix_case_insensitive(self):
        assert normalize_ticker("WIPRO.ns") == "WIPRO"


class TestNormalizeTickerNullsAndInvalid:
    """Inputs that should return None."""

    def test_none_input(self):
        assert normalize_ticker(None) is None

    def test_empty_string(self):
        assert normalize_ticker("") is None

    def test_nan_string(self):
        assert normalize_ticker("nan") is None

    def test_placeholder_dash(self):
        assert normalize_ticker("-") is None

    def test_special_chars_only(self):
        # A ticker made of only symbols should not pass validation
        result = normalize_ticker("!!!")
        assert result is None

    def test_too_long_ticker(self):
        # > 20 chars after cleaning should be rejected
        result = normalize_ticker("AVERYLONGTICKERNAMETHATEXCEEDSLIMIT")
        assert result is None

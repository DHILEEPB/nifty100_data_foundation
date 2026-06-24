"""
normaliser.py — data normalisation utilities
---------------------------------------------
Two main functions: normalize_year() and normalize_ticker().

These exist because the Excel source files are inconsistent about how they
represent fiscal years and ticker symbols. Rather than handle edge cases
scattered throughout loader.py, we centralise the logic here.

Design note: Both functions return None on unrecoverable input rather than
raising exceptions. The loader handles None returns as rejection candidates.
The caller decides whether a None result is a hard failure or a warning.
"""

import re
import logging
from typing import Optional, Union

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Year normalisation
# ---------------------------------------------------------------------------

# Fiscal years in the source data appear in several formats:
#   "2022-23", "FY2023", "FY 2023", "2023", 2023 (int), "Mar-23", "23"
# We normalise everything to a 4-digit ending year: 2023 for "2022-23".
#
# Valid range: 2000–2030. Anything outside this is almost certainly a data
# error (e.g. a misread cell from Excel).

_VALID_YEAR_MIN = 2000
_VALID_YEAR_MAX = 2030

# Compiled patterns ordered by specificity (most specific first)
_YEAR_PATTERNS = [
    # "2022-23" or "2022-2023"
    re.compile(r'^(\d{4})[-/](\d{2,4})$'),
    # "FY2023" or "FY 2023" or "FY23"
    re.compile(r'^FY\s*(\d{2,4})$', re.IGNORECASE),
    # "Mar-23" or "Mar 2023"
    re.compile(r'^[A-Za-z]{3}[-\s](\d{2,4})$'),
    # plain "2023" or "23"
    re.compile(r'^(\d{2,4})$'),
]


def normalize_year(raw: Union[str, int, float, None]) -> Optional[int]:
    """
    Normalise a raw fiscal year value to a 4-digit integer.

    Returns the 4-digit ending year (e.g. "2022-23" → 2023) or None
    if the value can't be parsed or falls outside _VALID_YEAR_MIN/_MAX.

    >>> normalize_year("2022-23")
    2023
    >>> normalize_year("FY2023")
    2023
    >>> normalize_year("Mar-23")
    2023
    >>> normalize_year(None)  # returns None, no exception
    """
    if raw is None:
        return None

    # Floats come from Excel cells that should be integers (e.g. 2023.0)
    if isinstance(raw, float):
        if raw != raw:  # NaN check — float('nan') != float('nan')
            return None
        raw = int(raw)

    if isinstance(raw, int):
        return _validate_year(raw)

    # From here, treat as string
    raw_str = str(raw).strip()
    if not raw_str or raw_str.lower() in ('nan', 'none', 'null', '-', 'n/a'):
        return None

    # Try range pattern first: "2022-23"
    m = _YEAR_PATTERNS[0].match(raw_str)
    if m:
        start = int(m.group(1))
        end_raw = m.group(2)
        if len(end_raw) == 2:
            # "23" → derive century from start year
            century = (start // 100) * 100
            end = century + int(end_raw)
            # Handle century rollover: 1999-00 → 2000
            if end < start:
                end += 100
        else:
            end = int(end_raw)
        return _validate_year(end)

    # FY prefix: "FY2023", "FY23"
    m = _YEAR_PATTERNS[1].match(raw_str)
    if m:
        return _validate_year(_expand_2digit(int(m.group(1))))

    # Month prefix: "Mar-23", "Mar 2023"
    m = _YEAR_PATTERNS[2].match(raw_str)
    if m:
        return _validate_year(_expand_2digit(int(m.group(1))))

    # Plain number: "2023" or "23"
    m = _YEAR_PATTERNS[3].match(raw_str)
    if m:
        return _validate_year(_expand_2digit(int(m.group(1))))

    logger.warning("normalize_year: unrecognised format %r", raw)
    return None


def _expand_2digit(year: int) -> int:
    """Convert 2-digit year to 4-digit. 00–29 → 2000–2029, 30–99 → 1930–1999."""
    if year < 100:
        return 2000 + year if year <= 29 else 1900 + year
    return year


def _validate_year(year: int) -> Optional[int]:
    if _VALID_YEAR_MIN <= year <= _VALID_YEAR_MAX:
        return year
    logger.warning("normalize_year: year %d out of valid range [%d, %d]",
                   year, _VALID_YEAR_MIN, _VALID_YEAR_MAX)
    return None


# ---------------------------------------------------------------------------
# Ticker normalisation
# ---------------------------------------------------------------------------

# NSE ticker symbols on NIFTY100 are typically 2–20 uppercase alphanumeric
# characters. Some source files include the exchange suffix ("RELIANCE.NS")
# or a leading/trailing space. A few have been observed with "&" in the name
# (e.g. "M&M" → normalised as "MM" would be wrong; we preserve it as "M&M").
#
# Allowed characters after stripping: A-Z, 0-9, &, -, .
# The suffix ".NS" and ".BO" is stripped — we store bare NSE tickers.

_EXCHANGE_SUFFIXES = re.compile(r'\.(NS|BO|NSE|BSE)$', re.IGNORECASE)
_VALID_TICKER = re.compile(r'^[A-Z0-9&\-\.]{1,20}$')

# Known alias/alias corrections from source data review
# These were identified during Day 06 spot-check
_TICKER_ALIASES: dict[str, str] = {
    'BAJAJ-AUTO': 'BAJAJ-AUTO',   # hyphenated — keep as-is
    'M&M':        'M&M',
    'L&T':        'L&T',
    'HCLTECH':    'HCLTECH',
    'LTIM':       'LTIM',         # LTIMindtree rebranded from LTIMINDTREE
}


def normalize_ticker(raw: Union[str, None]) -> Optional[str]:
    """
    Normalise a raw ticker symbol to uppercase, stripped, exchange-suffix removed.

    Returns None if:
    - input is None/empty/NaN
    - result doesn't match the valid ticker pattern after cleaning

    >>> normalize_ticker("reliance.NS")
    'RELIANCE'
    >>> normalize_ticker("  INFY  ")
    'INFY'
    >>> normalize_ticker("M&M")
    'M&M'
    >>> normalize_ticker(None)
    """
    if raw is None:
        return None

    raw_str = str(raw).strip()
    if not raw_str or raw_str.lower() in ('nan', 'none', 'null', '-', 'n/a', ''):
        return None

    # Strip exchange suffix
    cleaned = _EXCHANGE_SUFFIXES.sub('', raw_str).strip().upper()

    # Apply known aliases (handles rebranded tickers)
    if cleaned in _TICKER_ALIASES:
        return _TICKER_ALIASES[cleaned]

    # Validate
    if not _VALID_TICKER.match(cleaned):
        logger.warning("normalize_ticker: invalid ticker after cleaning: %r (original: %r)",
                       cleaned, raw)
        return None

    if len(cleaned) < 2:
        logger.warning("normalize_ticker: ticker too short: %r", cleaned)
        return None

    return cleaned

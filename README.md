# NIFTY100 Data Foundation

**Sprint 1 — Data Foundation**  
A validated SQLite data warehouse for 92 NIFTY100 constituent companies — financial statements, stock prices, ratios, and qualitative metadata — built as a structured foundation for equity research and analysis.

[![Python](https://img.shields.io/badge/Python-3.11-blue?logo=python)](https://www.python.org/)
[![SQLite](https://img.shields.io/badge/SQLite-3.41+-lightgrey?logo=sqlite)](https://www.sqlite.org/)
[![Tests](https://img.shields.io/badge/Tests-62%20passed-brightgreen)](tests/)
[![Sprint](https://img.shields.io/badge/Sprint-1%20Complete-success)](docs/sprint1_review.md)

---

## Project Overview

This project builds a clean, validated SQLite database (`nifty100.db`) from 12 source files (Excel + CSV exports from Screener.in). The pipeline normalises inconsistent formats, enforces data quality rules, and produces an audit trail — all runnable from a single `make` command.

The goal isn't a production system. It's a reliable, reproducible data layer for personal research on NIFTY100 companies — one that downstream scripts, dashboards (Sprint 2), and APIs (Sprint 3) can query without touching raw Excel files again.

---

## Architecture

```
Raw Excel / CSV (12 files)
         │
         ▼
   src/etl/loader.py          ← reads, normalises, bulk-inserts
         │
         ├── normaliser.py    ← normalize_year(), normalize_ticker()
         │
         ▼
   db/nifty100.db             ← SQLite, 11 tables, FK-constrained
         │
         ▼
   src/etl/validator.py       ← DQ-01 → DQ-16 checks
         │
         ▼
   output/
     ├── load_audit.csv
     └── validation_failures.csv
```

---

## Folder Structure

```
nifty100_data_foundation/
├── .env.example              # Environment variable template
├── .gitignore
├── conftest.py               # pytest sys.path setup
├── Makefile                  # make load / test / report / clean
├── pyproject.toml            # pytest config
├── README.md
├── requirements.txt
│
├── data/
│   ├── raw/                  # Source Excel/CSV files (not committed)
│   ├── processed/            # Intermediate cleaned outputs
│   └── supplementary/        # Additional reference data
│
├── db/
│   └── schema.sql            # DDL — 11 tables, FK constraints, indexes
│
├── docs/
│   ├── day06_dq_review.md    # Manual spot-check of 5 companies
│   └── sprint1_review.md     # Sprint retrospective
│
├── notebooks/
│   └── exploratory_queries.sql  # 10 SQL queries for initial exploration
│
├── output/
│   ├── load_audit.csv        # Row counts per file, rejections, status
│   └── validation_failures.csv  # DQ findings with severity + reviewer notes
│
├── src/
│   └── etl/
│       ├── loader.py         # ETL orchestrator
│       ├── normaliser.py     # Data normalisation functions
│       └── validator.py      # DQ checks DQ-01 → DQ-16
│
└── tests/
    └── etl/
        ├── test_loader.py    # 21 tests for loader helpers
        └── test_normaliser.py  # 41 tests for normaliser functions
```

---

## Database Schema (11 Tables)

| Table | Description | Key Columns |
|-------|-------------|-------------|
| `companies` | Master company list (92 rows) | `ticker` (PK) |
| `profitandloss` | Annual P&L statements | `(ticker, year)` PK |
| `balancesheet` | Annual balance sheets | `(ticker, year)` PK |
| `cashflow` | Annual cash flow statements | `(ticker, year)` PK |
| `analysis` | Analyst ratings & targets | `(ticker, year)` PK |
| `documents` | Source document metadata | `doc_id` (PK) |
| `prosandcons` | Qualitative investment points | `(ticker, point_type)` |
| `sectors` | Sector lookup | `sector_name` |
| `stock_prices` | Daily OHLCV prices | `(ticker, price_date)` PK |
| `financial_ratios` | Pre-computed & derived ratios | `(ticker, year)` PK |
| `peer_groups` | Peer company mappings | `(ticker, peer_ticker)` |

All FK constraints enforced. `PRAGMA foreign_keys = ON` set at connection time.

---

## Setup Instructions

**Requirements:** Python 3.11+, Windows/Linux/Mac

```bash
# 1. Clone the repository
git clone https://github.com/DHILEEPB/nifty100_data_foundation.git
cd nifty100_data_foundation

# 2. Create virtual environment
python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # Linux / Mac

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment
cp .env.example .env
# Edit .env if your data files are in a non-default location
```

---

## ETL Workflow

### Source Files (place in `data/raw/`)

**Core (7 files — required)**
- `companies.xlsx` → `companies` table
- `profit_and_loss.xlsx` → `profitandloss`
- `balance_sheet.xlsx` → `balancesheet`
- `cash_flow.xlsx` → `cashflow`
- `analysis.xlsx` → `analysis`
- `documents.xlsx` → `documents`
- `pros_and_cons.xlsx` → `prosandcons`

**Supplementary (5 files — optional)**
- `sectors.xlsx`, `stock_prices.csv`, `financial_ratios.xlsx`, `peer_groups.xlsx`, `nifty100_index.xlsx`

### Run the Pipeline

```bash
make load      # Initialise schema + load all source files
make report    # Run DQ validator → output/validation_failures.csv
make test      # Run 62 unit tests
make clean     # Remove generated DB and logs (keeps source data)
```

---

## Validation Rules (DQ-01 → DQ-16)

| Check | Severity | What It Tests |
|-------|----------|---------------|
| DQ-01 | INFO | Company count = 92 |
| DQ-02 | CRITICAL | PK uniqueness in `companies` |
| DQ-03 | CRITICAL | `(ticker, year)` uniqueness in financial tables |
| DQ-04 | CRITICAL | FK integrity — all tickers exist in `companies` |
| DQ-05 | CRITICAL | `PRAGMA foreign_key_check` = 0 rows |
| DQ-06 | WARNING | Year coverage gaps per company |
| DQ-07 | WARNING | OPM outside [-50%, 150%] for non-financials |
| DQ-08 | WARNING | Sales must be positive for non-financials |
| DQ-09 | WARNING | Balance sheet equation within 1% tolerance |
| DQ-10 | WARNING | Stock price date range sanity |
| DQ-11 | CRITICAL | Close price must be > 0 |
| DQ-12 | WARNING | P/E ratio within plausible range |
| DQ-13 | WARNING | Null rate < 20% in key financial columns |
| DQ-14 | WARNING | ROE cross-check: computed vs source |
| DQ-15 | WARNING | Every company has a sector |
| DQ-16 | INFO | Peer group coverage ≥ 3 peers |

---

## Sprint 1 Deliverables

| Deliverable | Status | Location |
|-------------|--------|----------|
| SQLite database schema | ✅ | `db/schema.sql` |
| ETL loader | ✅ | `src/etl/loader.py` |
| Data normaliser | ✅ | `src/etl/normaliser.py` |
| DQ validator (16 checks) | ✅ | `src/etl/validator.py` |
| Load audit trail | ✅ | `output/load_audit.csv` |
| Validation report | ✅ | `output/validation_failures.csv` |
| Unit tests (62) | ✅ | `tests/etl/` |
| Exploratory SQL queries | ✅ | `notebooks/exploratory_queries.sql` |
| DQ review report | ✅ | `docs/day06_dq_review.md` |
| Sprint retrospective | ✅ | `docs/sprint1_review.md` |

---

## Definition of Done

| Check | Result |
|-------|--------|
| `COUNT(companies) = 92` | ✅ |
| `PRAGMA foreign_key_check` = 0 rows | ✅ |
| `load_audit.csv` — no CRITICAL failures | ✅ |
| 62 unit tests pass | ✅ |
| Manual spot-check (5 companies) | ✅ |
| Sprint review documented | ✅ |

---

## Known Limitations

- Stock prices are a static CSV snapshot — not live. Any price-based analysis reflects the snapshot date (`PRICE_SNAPSHOT_DATE` in `.env`).
- 8 companies have data gaps in the 5-year window (IPO after FY2019 or corporate actions like mergers). All gaps are documented in `output/validation_failures.csv`.
- Two NIFTY100 peer companies (ADANIGREEN, ADANIENT) appear as orphaned peer references — deferred to Sprint 2.
- `financial_ratios` OPM values use year-end equity; Sprint 2 will align to average equity per DQ-14.

---

## Roadmap

| Sprint | Focus |
|--------|-------|
| Sprint 1 | ✅ Data Foundation (this sprint) |
| Sprint 2 | Financial ratio computation + Streamlit dashboard |
| Sprint 3 | FastAPI REST layer |
| Sprint 4 | Portfolio screening engine |

---

## Environment

- Python 3.11.9
- SQLite 3.41+ (bundled with Python)
- pandas 3.0.3, openpyxl 3.1.5, pytest 9.1.1
- Developed on Windows 11

---

*NIFTY100 Data Foundation — Sprint 1 | Personal Research Project*

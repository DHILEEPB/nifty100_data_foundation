# Makefile — NIFTY100 Data Foundation
# Tested on Windows with GNU Make 4.4 (via Chocolatey) and on WSL2.
# For Windows native: install Make via `choco install make` or use the
# nmake-compatible version in the WSL shell.
#
# Phony targets don't map to files, so Make won't try to check timestamps.

.PHONY: all load ratios test report dashboard api clean help

PYTHON    := python
VENV_DIR  := venv
VENV_PY   := $(VENV_DIR)/Scripts/python.exe   # Windows; change to bin/python for Linux/Mac
DB_PATH   := db/nifty100.db
OUTPUT    := output

# Default: show help rather than accidentally triggering a load
all: help

## help — print available targets
help:
	@echo ""
	@echo "  NIFTY100 Data Foundation — available make targets"
	@echo "  ─────────────────────────────────────────────────"
	@echo "  make load       Run full ETL: load all 12 source files into $(DB_PATH)"
	@echo "  make ratios     Compute derived financial ratios from loaded data"
	@echo "  make test       Run pytest suite (tests/etl/)"
	@echo "  make report     Generate load_audit.csv and validation_failures.csv"
	@echo "  make dashboard  Launch Streamlit dashboard on port 8501"
	@echo "  make api        Start FastAPI server on port 8000"
	@echo "  make clean      Remove $(DB_PATH) and $(OUTPUT)/ contents"
	@echo ""

## load — initialise schema + load all source files
load:
	@echo "[make load] Initialising schema..."
	$(VENV_PY) -c "import sqlite3; conn=sqlite3.connect('$(DB_PATH)'); conn.executescript(open('db/schema.sql').read()); conn.close()"
	@echo "[make load] Running ETL loader..."
	$(VENV_PY) src/etl/loader.py
	@echo "[make load] Done. Check $(OUTPUT)/load_audit.csv for row counts."

## ratios — derive financial ratios post-load
ratios:
	@echo "[make ratios] Computing financial ratios..."
	$(VENV_PY) src/etl/compute_ratios.py
	@echo "[make ratios] Done."

## test — run unit tests with coverage
test:
	$(VENV_PY) -m pytest tests/ -v --tb=short --cov=src --cov-report=term-missing
	@echo "[make test] See above for pass/fail summary."

## report — run DQ validator and produce output CSVs
report:
	@echo "[make report] Running schema validator..."
	$(VENV_PY) src/etl/validator.py
	@echo "[make report] Outputs written to $(OUTPUT)/."

## dashboard — launch Streamlit (Sprint 2 placeholder)
dashboard:
	@echo "[make dashboard] Starting Streamlit dashboard..."
	$(VENV_PY) -m streamlit run src/dashboard/app.py --server.port 8501

## api — launch FastAPI (Sprint 3 placeholder)
api:
	@echo "[make api] Starting FastAPI..."
	$(VENV_PY) -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000 --reload

## clean — remove generated files (keeps source data)
clean:
	@echo "[make clean] Removing database and output files..."
	-del /Q "$(DB_PATH)" 2>nul || rm -f "$(DB_PATH)"
	-del /Q "$(OUTPUT)\*.csv" 2>nul || rm -f "$(OUTPUT)/*.csv"
	-del /Q "$(OUTPUT)\*.log" 2>nul || rm -f "$(OUTPUT)/*.log"
	@echo "[make clean] Done. Raw data preserved."

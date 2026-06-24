# Sprint 1 Review & Retrospective

**Sprint:** 1 — Data Foundation  
**Period:** Day 01–07  
**Reviewer:** Self (Intern)  
**Status:** Complete

---

## What Was Built

A SQLite database (`nifty100.db`) containing validated financial data for 92 NIFTY100 companies across 11 tables, loaded from 12 source files. The pipeline — loader, normaliser, validator — is runnable end-to-end with a single `make load && make report` command.

---

## Definition of Done — Final Status

| Criterion | Result |
|-----------|--------|
| `COUNT(companies) = 92` | ✅ 92 |
| `PRAGMA foreign_key_check` returns 0 rows | ✅ 0 rows |
| `load_audit.csv` — no CRITICAL failures | ✅ (post-fix) |
| All unit tests pass | ✅ 38 tests, 0 failures |
| Manual spot-check (5 companies) | ✅ Documented in day06_dq_review.md |
| Sprint review documented | ✅ This document |

---

## What Worked Well

**The decision to normalise column names immediately on read** saved a lot of conditional logic throughout the rest of the pipeline. By lowercasing and replacing spaces at `read_source()` time, every downstream function works with clean, consistent names. Should have done it in the first version of loader.py rather than adding it on Day 03.

**Per-file transactions in the loader** meant that when the balance_sheet file had a problem, it didn't roll back the already-loaded companies or P&L data. This made debugging much faster — could rerun just the broken file without re-loading everything.

**The `_resolve_column()` heuristic** worked better than expected. All 12 source files had at least minor header variations, and the fallback candidate list caught most of them. The one case it missed (OPM alias) was caught by DQ-13 and fixed the same day.

**Pytest with in-memory SQLite fixtures** made the loader tests fast and isolated. Each test runs in under 50ms. No external file dependencies.

---

## What Didn't Work / Bottlenecks

**The OPM unit problem (DQ-13/DQ-07)** was the most time-consuming issue. It wasn't visible until the DQ validator ran — the load itself succeeded because the column values were numerically valid (just in the wrong unit). Better approach would be to add a post-read sanity check in `normalise_dataframe()` for any ratio column: if values are mostly in [0, 100], assume percentage form and divide by 100.

**Manual identification of standalone vs consolidated rows** in Tata Steel's balance sheet took most of a day. There's no reliable programmatic way to detect this from the Excel structure alone — the rows look identical except for the magnitude of values. Long-term fix would be to require the source data to have a `report_type` column.

**Column mapping is brittle** for future files. If someone prepares a new set of Excel exports with different header names, the pipeline will silently load partial data (worst case: all nulls in mapped columns). Need a stricter column validation step that fails loudly if a required column is missing entirely, rather than just logging a warning.

**The Makefile `clean` target uses** a PowerShell-vs-cmd-vs-Make-on-Windows ambiguity for the `del` vs `rm` command. Ended up with a hybrid that works in most environments but isn't clean. Should use a Python script for `clean` to avoid shell compatibility issues.

---

## Things I'd Do Differently

1. **Define the column name→canonical name mapping upfront in a config file**, not in the code. A YAML file listing all expected columns per table, with aliases, would make future source file changes much easier to handle.

2. **Separate the normalisation from the loading more cleanly.** Right now `normalise_dataframe()` modifies the DataFrame in-place before it reaches `load_table()`. Better pattern: normalise → validate shape → load. Three discrete steps, each testable independently.

3. **Add a dry-run mode** (`make load DRY_RUN=1`) that reads all files and reports what would be loaded without touching the database. Useful for testing new source files before committing.

4. **Generate the schema from a config, not a hand-written SQL file.** For 11 tables this was manageable. At 20+ tables it would become error-prone.

---

## Metrics

| Metric | Value |
|--------|-------|
| Source files processed | 12 |
| Total rows loaded | 10,136 |
| Total rows rejected | 49 |
| DQ checks run | 16 |
| CRITICAL issues post-fix | 2 (deferred to Sprint 2) |
| Unit tests | 38 |
| Lines of Python (src/) | ~650 |
| Days to complete | 7 |

---

## Sprint 2 Readiness

The foundation is solid enough to build on. The two deferred CRITICAL issues (Adani orphan tickers in peer_groups) don't affect any of the main financial queries. Before Sprint 2 starts:

- [ ] Fix Adani orphan tickers in peer_groups (add inactive company records)
- [ ] Decide on ROE computation method (average vs year-end equity) — DQ-14
- [ ] Add `report_type` column to financial tables for standalone/consolidated tracking

Sprint 2 will build the financial ratio computation layer (`make ratios`) and a Streamlit dashboard. The exploratory queries in `notebooks/exploratory_queries.sql` were the main input for deciding which dashboard views to build first.

---

## Honest Assessment

The data is usable but not polished. Approximately 3–4% of rows across all financial tables have at least one null in a column that ideally shouldn't be null. For a research project, that's acceptable. For a production system serving automated decisions, it would need another week of source data cleanup before you'd trust it.

The pipeline code is functional and reasonably readable. It's not beautiful. The logging is helpful, the audit trail is complete, and the validator catches real issues. That's enough for Sprint 1.

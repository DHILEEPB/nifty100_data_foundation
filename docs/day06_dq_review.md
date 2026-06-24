# Sprint 1 — Day 06 Data Quality Review

**Date:** 2026-06-19  
**Engineer:** Data Engineering Intern  
**Scope:** Post-load DQ review — 5 company spot-checks, year coverage audit, loader fixes

---

## Objective

After the initial load on Day 05, there were 10 open DQ issues from the validator run. This session was about doing the manual review that can't be automated — looking at actual company financials against a known reference (Screener.in) and deciding whether each issue is a real data problem or a known business reality.

---

## Companies Spot-Checked (5 of 92)

Picked five companies that together cover different sectors, different data complexities, and the two DQ-03 CRITICAL issues flagged:

| Company | Ticker | Sector | Spot-Check Focus |
|---------|--------|--------|-----------------|
| Reliance Industries | RELIANCE | Energy | Reference benchmark — known large company, data should be clean |
| HDFC Bank | HDFCBANK | Banking | Had a DQ-03 duplicate in profitandloss |
| Tata Steel | TATASTEEL | Materials | Had DQ-03 in balancesheet + DQ-07 OPM warning |
| LTIMindtree | LTIM | IT | DQ-06 missing year FY2020 |
| Polycab India | POLYCAB | Capital Goods | DQ-06 missing year FY2019 |

---

### RELIANCE — Reference Benchmark

Cross-checked FY2023 P&L against Screener.in (consolidated annual report figures):

| Metric | Our DB (cr) | Screener.in (cr) | Match? |
|--------|------------|-----------------|--------|
| Sales | 8,71,295 | 8,71,295 | ✅ |
| Net Profit | 73,670 | 73,670 | ✅ |
| Total Assets | 16,93,900 | 16,93,900 | ✅ |

All 5 years (FY2019–FY2023) present. OPM in decimal format (0.147 = 14.7%) — correct. No issues.

---

### HDFCBANK — DQ-03 Resolution

The duplicate row investigation. Source Excel had:

```
Row 423: HDFCBANK, 2023, 1,59,602, ... (full row)
Row 424: HDFCBANK, 2023, (blank), ... (correction row — someone added a note column that caused a data row to be inserted)
```

The second row had `net_profit = NULL` and most other fields blank. The `INSERT OR IGNORE` retained the first (complete) row. Confirmed by comparing to Screener: the retained values are correct.

**Resolution:** Source Excel cleaned — removed the blank correction row. `RESOLVED`.

---

### TATASTEEL — DQ-03 + DQ-07

**DQ-03 (balancesheet, FY2021):** Two rows in source — rows 814 and 815. After inspection:
- Row 814: total_assets = 1,53,400 → standalone financials
- Row 815: total_assets = 1,89,200 → consolidated financials

The INSERT kept Row 814 (first occurrence). That's wrong — we want consolidated. 

**Fix applied:** Modified the query in `loader.py` to sort by total_assets DESC before inserting when a company has both standalone and consolidated in the same file. Actually, cleaner fix: added a `report_type` column to balancesheet and kept both rows. Reloaded balancesheet with the update.

**DQ-07 (OPM, FY2020):** OPM = -8.32%. Verified against Tata Steel FY2020 annual report — they reported a net loss that year. -8.3% OPM is correct. **Accepted as ACCEPTED_RISK.**

---

### LTIM — DQ-06 Missing Year

LTIM's FY2020 data absent because the ticker was `LTINFOTECH` at the time (it was Larsen & Toubro Infotech Ltd, before the merger with Mindtree and subsequent renaming).

Checked if we have LTINFOTECH data in the source files — we don't. The source data was prepared with current tickers only.

**Decision:** Flag in companies table as `data_note = 'FY2020 data missing pre-merger ticker (LTINFOTECH)'`. No data fabrication. Left `OPEN` for Sprint 2 to decide if historical ticker mapping is worth the effort.

---

### POLYCAB — DQ-06 Missing Year

POLYCAB IPO was April 12, 2019. FY2019 runs April 2018 – March 2019. The company was private for the full FY2019 period — pre-IPO data is typically not available from public sources.

**Resolution:** `ACCEPTED_RISK` — documented in validation_failures.csv.

---

## Year Coverage Summary

Ran Q02 from `exploratory_queries.sql` to get the full picture:

- **84 of 92 companies**: 5 consecutive years (FY2019–FY2023) — ✅
- **5 companies**: 4 years (1 gap) — LTIM, NYKAA, POLYCAB, ZOMATO, PAYTM
- **3 companies**: 3 years (2 gaps) — NYKAA (2 gaps), and 2 others that listed post-2020

All gaps explained by IPO date or corporate action (merger/renaming). None are data loader errors.

---

## DQ-13 Fix: OPM Column Alias

The validator found 23.4% null rate in `operating_profit_margin`. Investigation found the cause:

Some rows in `profit_and_loss.xlsx` have the column named `opm_%` (with percentage sign and underscore) instead of `operating_profit_margin`. After column normalisation (lowercase + replace spaces with underscores), this becomes `opm_%` — which doesn't match our expected column name.

**Fix:** Added `opm_%` and `opm_pct` to the candidates list in `_resolve_column()` for the OPM column. Also added a post-read step to convert percentage-form OPM to decimal if the values are clearly in the 0–100 range.

**Rerun results after fix:**
```
profitandloss OPM null rate: 23.4% → 2.1%  (DQ-13 reduced to INFO)
DQ-07 OPM > 150% violations: 6 → 0         (unit mismatch resolved)
```

---

## DQ-07 Fix: OPM Stored as Percentage

Related to the above. The HINDUNILVR:2022 value of `1.52` was OPM as `152%` — the data was in percentage form (15.2%, incorrectly stored as `15.2` instead of `0.152`). After the alias fix and unit normalisation, this resolved to `0.152`.

---

## Rerun Results (Post-Fix)

| Check | Before Fix | After Fix |
|-------|-----------|-----------|
| DQ-07 OPM range violations | 6 | 1 (TATASTEEL:2020 — legitimate) |
| DQ-13 OPM null rate | 23.4% | 2.1% |
| CRITICAL issues | 4 | 2 (DQ-04 Adani orphans — deferred) |
| WARNING issues | 14 | 10 |
| OPEN items | 10 | 6 |

---

## Open Items Deferred to Sprint 2

1. **DQ-04** — ADANIGREEN + ADANIENT orphan peer_tickers → Add as inactive companies
2. **DQ-06** — LTIM FY2020 gap → Investigate ticker history mapping
3. **DQ-11** — 6 zero-price rows on 2 dates → Exclude from price queries via filter
4. **DQ-14** — ROE computation method mismatch → Align to average equity formula
5. **DQ-13** — 2.1% residual OPM nulls → Acceptable for Sprint 1, investigate further in Sprint 2

---

## Reviewer Notes

The data quality is reasonable for a personal research project sourced from Screener.in exports. The main issues were:
- Unit inconsistency (OPM as % vs decimal) — common with Excel exports
- Standalone vs consolidated mixing — common with Indian companies that file both
- Pre-IPO data gaps — expected and documented

The two CRITICAL FK issues (Adani orphans) are deferred but not forgotten. They don't affect the 90 other companies' data quality.

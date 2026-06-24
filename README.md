# 📊 Finance Automation Pipeline

> End-to-end Python pipeline for automated financial reporting, bank reconciliation, and GAAP-compliant statement generation.

---

## 🗂️ Repository Structure

```
finance-pipeline/
├── config/
│   ├── chart_of_accounts.py   # Account code → statement line mapping
│   └── pipeline_config.py     # Paths, periods, thresholds, company meta
│
├── data/
│   ├── raw/                   # ERP extracts (GL, bank statement, trial balance)
│   ├── processed/             # Cleaned, reconciled data post-ETL
│   └── reconciliation/        # Recon reports & exception logs
│
├── src/
│   ├── data_generation/       # ← PHASE 1 (complete)
│   │   ├── generate_gl.py              # 24-month general ledger with anomalies
│   │   ├── generate_bank_statement.py  # Bank feed with controlled mismatches
│   │   ├── generate_trial_balance.py   # Period trial balance & opening balances
│   │   └── run_data_generation.py      # Master runner
│   │
│   ├── etl/                   # ← PHASE 2 (complete)
│   │   ├── etl_pipeline.py    # Extract → Transform → Load into SQLite
│   │   └── data_quality.py    # 8 validation checks, exception logging
│   │
│   ├── reconciliation/        # ← PHASE 3 (complete)
│   │   ├── bank_reconciliation.py    # Fuzzy-match GL cash entries ↔ bank feed
│   │   ├── reconciliation_report.py  # Period summaries & cash position statements
│   │   └── run_reconciliation.py     # Orchestrator — writes DB tables + exception log
│   │
│   ├── statements/            # ← PHASE 4 (complete)
│   │   ├── statement_builder.py     # Core: cumulative BS balances, RE roll-forward
│   │   ├── income_statement.py      # GAAP Income Statement + YoY
│   │   ├── balance_sheet.py         # Classified Balance Sheet + YoY
│   │   ├── cash_flow.py             # Indirect-method Cash Flow Statement
│   │   ├── ratios.py                # Liquidity/Leverage/Profitability/Efficiency
│   │   └── run_statements.py        # Orchestrator — pre-flight validation + reports
│   │
│   └── export/                # ← PHASE 5 (complete)
│       ├── export_excel.py    # 6-tab workbook (IS, BS, CF, Ratios, Trend, Recon)
│       ├── export_html.py     # Self-contained HTML dashboard with Chart.js
│       ├── export_pdf.py      # Boardroom PDF via ReportLab Platypus
│       └── run_exports.py     # Orchestrator — generates all 3 formats
│
├── reports/                   # Generated output files
├── docs/                      # ← PHASE 6 (complete)
│   ├── architecture_diagram.svg      # Data flow: ERP → ETL → DB → Statements → Export
│   ├── Data_Dictionary.docx          # Account code → statement line mapping, all 35 accounts
│   ├── SOP_Month_End_Close.docx      # Non-technical step-by-step guide for FP&A teams
│   ├── Executive_Pitch_Deck.pptx     # 6-slide deck: problem, solution, results, architecture
│   └── Deployment_Guide.docx         # Developer setup, GitHub, cron scheduling
├── tests/                     # Unit & integration tests
├── scripts/                   # cron / Prefect scheduling scripts
└── requirements.txt
```

---

## ⚡ Quick Start

```bash
# 1. Clone and set up environment
git clone https://github.com/yourname/finance-pipeline.git
cd finance-pipeline
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# 2. Generate simulated ERP data (Phase 1)
python src/data_generation/run_data_generation.py

# 3. Run ETL: validate, transform, load into SQLite (Phase 2)
python src/etl/etl_pipeline.py

# 4. Run automated bank reconciliation (Phase 3)
python src/reconciliation/run_reconciliation.py

# 5. Generate financial statements: IS, BS, Cash Flow, Ratios (Phase 4)
python src/statements/run_statements.py

# 6. Export reports (Phase 5)
python src/export/run_exports.py
```

---

## 📁 Data Files Generated (Phase 1)

| File | Rows | Description |
|------|------|-------------|
| `general_ledger.csv` | ~7,300 | Double-entry GL with 27 injected anomalies |
| `bank_statement.csv` | ~1,450 | Bank feed with timing diffs & bank-only items |
| `trial_balance.csv` | ~670 | Period-level account balances |
| `opening_balances.csv` | 23 | Prior-year BS opening positions |

---

## 🔬 Anomalies Injected (for reconciliation testing)

| Type | Count | Purpose |
|------|-------|---------|
| `UNBALANCED` | 5 | Journal entries where DR ≠ CR |
| `DUPLICATE` | 8 | Identical transactions posted twice |
| `INVALID_ACCOUNT` | 6 | Account codes not in Chart of Accounts |
| `LARGE_ROUND` | 8 | Suspiciously large round-number payments |
| Missing bank matches | 6 | GL cash entries with no bank counterpart |

---

## 🏦 Bank Reconciliation Results (Phase 3)

Layered matching strategy (EXACT → STRONG → AMOUNT tiers) on date + amount + fuzzy description, run independently per period:

| Metric | Result |
|--------|--------|
| GL cash entries matched | 1,415 / 1,421 (99.58%) |
| Bank entries matched | 1,415 / 1,448 (97.72%) |
| Match-tier breakdown | EXACT: 322 · STRONG: 913 · AMOUNT: 180 |
| Matcher validation accuracy* | 100% (1,415 / 1,415) |
| Periods reconciled to $0.00 | 24 / 24 |

\* *Validated against a hidden ground-truth link generated alongside the simulated data — not available to the matcher itself.*

**Outstanding items surfaced** (6 unmatched GL + 33 unmatched bank): outstanding checks/deposits in transit, monthly bank fees, quarterly interest credits, and one NSF item — each written to `exception_log.csv` with a `RECON_*` code and a month-end **Bank Reconciliation Statement** (`data/reconciliation/cash_position_statements.txt`) that ties Adjusted Bank Balance to Adjusted Book Balance for every period.

---

## 📑 Financial Statement Results (Phase 4)

Three core GAAP statements + a board-ready ratio package, generated for every period and cross-validated before any report is written:

| Statement | Method | Cross-Check |
|-----------|--------|--------------|
| Income Statement | Period flows from `trial_balance`, GAAP notation | Subtotal chain validated against canonical `get_net_income()` |
| Balance Sheet | Cumulative balances (opening + all activity to date), with Retained Earnings rolled forward by Net Income | Validated against `check_accounting_equation()` — **balances to $0.00 in all 24/24 periods** |
| Cash Flow Statement | Indirect method (Net Income + D&A + working capital changes), CFI/CFF from BS account deltas | Derived ending cash cross-checked against the Balance Sheet's actual cash balance — **ties out in all 24/24 periods** |
| Ratios | Current Ratio, Debt-to-Equity, Operating Margin (+ Quick Ratio, ROA/ROE, DSO/DPO) | Computed from the same validated IS/BS, with YoY variance vs the same period one year prior |

**2024-12 headline:** Total Assets $9.2M · Net Income -$15K (Net Margin -0.4%, a single soft month against a +79.5% YoY Net Income trend) · Current Ratio 1.33 · Debt-to-Equity 0.92 · DSO 31.2 days · DPO 43.6 days.

A meaningful share of Phase 4's effort went into *fixing Phase 1's simulated ledger* before it could support real statements — the original generator left Accounts Receivable uncollected and Accounts Payable unpaid, produced an Other Income line larger than core revenue, and used a tax-provisioning formula that didn't scale with expenses. Each was traced to its root cause, fixed at the generation source, and re-validated across all 24 periods rather than patched over in the reporting layer — the kind of data-quality debugging a real FP&A analyst inheriting a messy ledger would actually do.

---

## 📤 Export Outputs (Phase 5)

All three formats generated in under 5 seconds for `2024-12`:

| Format | File | Contents |
|--------|------|----------|
| **Excel** | `financial_report_2024-12.xlsx` | 6 tabs: Income Statement, Balance Sheet, Cash Flow, Key Ratios, 24-Month Trend, Recon Summary — GAAP notation, frozen panes, alternating row shading, YoY variance columns |
| **HTML** | `financial_dashboard_2024-12.html` | Self-contained single file — 6 KPI cards, 3 Chart.js charts (Net Income bar, Margin trend lines, Current Ratio line), full IS/BS tables with YoY, ratios, recon summary, exception log |
| **PDF** | `financial_report_2024-12.pdf` | 7-page boardroom report — Cover, Executive Summary, Income Statement, Balance Sheet, Cash Flow, Ratios, Recon Summary — navy/teal brand palette, page headers/footers, GAAP notation throughout |

---

## 🔮 Roadmap

- [x] **Phase 1** — Scaffold + simulated ERP/GL/bank data
- [x] **Phase 2** — ETL pipeline + SQLite loader + data quality checks
- [x] **Phase 3** — Automated bank reconciliation (fuzzy matching)
- [x] **Phase 4** — Income Statement, Balance Sheet, Cash Flow generation + ratios
- [x] **Phase 5** — Multi-format export (Excel, HTML dashboard, PDF)
- [x] **Phase 6** — Architecture diagram, data dictionary, SOP, pitch deck

---

## 🏢 Simulated Company

**Acme Corp Ltd** (ACME) | Reporting Standard: GAAP | Currency: USD  
Fiscal Year End: December | Auditor: PricewaterhouseCoopers LLP

"""
run_statements.py
==================
Phase 4 — Orchestration

Generates the full statement package for SIMULATION['current_period']
(and, where useful, a 24-month trend), then writes:

  Tables (finance.db):
    - statements_income          — one row per IS line item, per period
    - statements_balance_sheet    — one row per BS line item, per period
    - statements_cash_flow        — one row per CF line item, per period
    - statements_ratios           — one row per ratio, per period

  Files (reports/):
    - income_statement_{period}.txt
    - balance_sheet_{period}.txt
    - cash_flow_statement_{period}.txt
    - ratios_{period}.txt
    - statements_summary.json     — headline figures for all 24 periods
    - ratio_trend.csv              — full ratio trend for charting in Phase 5

Run:
    python src/statements/run_statements.py
"""

import sys
import json
import logging
from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from config.pipeline_config import DB_PATH, REPORTS, SIMULATION, COMPANY
from src.statements.income_statement import build_income_statement_with_yoy, format_income_statement_text
from src.statements.balance_sheet import build_balance_sheet_with_yoy, format_balance_sheet_text
from src.statements.cash_flow import build_cash_flow_statement_with_yoy, format_cash_flow_statement_text
from src.statements.ratios import compute_ratios_with_yoy, format_ratios_text, build_ratio_trend
from src.statements.statement_builder import get_net_income, check_accounting_equation, get_balance_sheet_snapshot

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(ROOT / "statements_run.log", mode="w"),
    ],
)
log = logging.getLogger("statements")


def _lines_to_df(lines: list[dict], period: str) -> pd.DataFrame:
    """Flatten a statement's `lines` list into a tidy DataFrame row-per-line-item."""
    rows = []
    for line in lines:
        rows.append({
            "period": period,
            "label": line["label"].strip(),
            "indent": line["indent"],
            "value": line["value"],
            "is_subtotal": line["is_subtotal"],
        })
    return pd.DataFrame(rows)


def run_statements():
    start = datetime.now()
    log.info("=" * 58)
    log.info("  FINANCE PIPELINE — STATEMENT GENERATION  (Phase 4)")
    log.info(f"  Run date: {start.strftime('%Y-%m-%d %H:%M:%S')}")
    log.info("=" * 58)

    engine = create_engine(f"sqlite:///{DB_PATH}")

    # ── Load source tables ────────────────────────────────────────────
    log.info("── LOAD ─────────────────────────────────────────────")
    tb = pd.read_sql("SELECT * FROM trial_balance", engine)
    ob = pd.read_sql("SELECT * FROM opening_balances", engine)
    log.info(f"  trial_balance:     {len(tb):,} rows")
    log.info(f"  opening_balances:  {len(ob):,} rows")

    current_period = SIMULATION["current_period"]
    log.info(f"  Current period:    {current_period}")

    # ── Validate every period BEFORE generating reports for one ──────
    # This is the same defensive cross-check pattern used in ETL/recon:
    # never present a single period's numbers without first confirming
    # the underlying ledger ties out across the WHOLE dataset.
    log.info("── PRE-FLIGHT VALIDATION (all 24 periods) ───────────")
    validation_errors = []
    for period in SIMULATION["periods"]:
        snap = get_balance_sheet_snapshot(tb, ob, period)
        eq = check_accounting_equation(snap)
        if not eq["is_balanced"]:
            validation_errors.append(f"{period}: Balance Sheet does not balance (diff=${eq['difference']:,.2f})")

    if validation_errors:
        log.error(f"  {len(validation_errors)} validation failure(s) found:")
        for e in validation_errors:
            log.error(f"    {e}")
        log.error("  Aborting statement generation — fix underlying data first.")
        raise RuntimeError("Pre-flight validation failed; see log for details.")
    log.info(f"  ✓ All {len(SIMULATION['periods'])} periods balance — proceeding")

    # ── Generate statements for the CURRENT period ────────────────────
    log.info("── GENERATE: CURRENT PERIOD STATEMENTS ───────────────")

    is_stmt = build_income_statement_with_yoy(tb, current_period)
    log.info(f"  Income Statement:  Net Income = ${is_stmt['net_income']:,.2f}  "
             f"(Net Margin {is_stmt['margins']['net_margin_pct']}%)")

    bs_stmt = build_balance_sheet_with_yoy(tb, ob, current_period)
    log.info(f"  Balance Sheet:     Total Assets = ${bs_stmt['total_assets']:,.2f}  "
             f"(Balanced: {bs_stmt['is_balanced']})")

    cf_stmt = build_cash_flow_statement_with_yoy(tb, ob, current_period)
    log.info(f"  Cash Flow:         Net Change = ${cf_stmt['net_change_in_cash']:,.2f}  "
             f"(Ties to BS: {cf_stmt['ties_to_balance_sheet']})")

    ratios = compute_ratios_with_yoy(tb, ob, current_period)
    log.info(f"  Ratios:            Current Ratio={ratios['headline']['current_ratio']}  "
             f"D/E={ratios['headline']['debt_to_equity']}  "
             f"Op.Margin={ratios['headline']['operating_margin_pct']}%")

    # ── Write text reports ─────────────────────────────────────────────
    log.info("── WRITE TEXT REPORTS ────────────────────────────────")
    REPORTS.mkdir(parents=True, exist_ok=True)
    company_name = COMPANY["name"]

    reports = {
        f"income_statement_{current_period}.txt":     format_income_statement_text(is_stmt, company_name),
        f"balance_sheet_{current_period}.txt":          format_balance_sheet_text(bs_stmt, company_name),
        f"cash_flow_statement_{current_period}.txt":     format_cash_flow_statement_text(cf_stmt, company_name),
        f"ratios_{current_period}.txt":                  format_ratios_text(ratios, company_name),
    }
    for filename, content in reports.items():
        path = REPORTS / filename
        with open(path, "w") as f:
            f.write(content)
        log.info(f"  ✓ {filename}")

    # ── Write to DB ────────────────────────────────────────────────────
    log.info("── LOAD TO DB (current period detail) ────────────────")
    is_df = _lines_to_df(is_stmt["lines"], current_period)
    bs_df = _lines_to_df(bs_stmt["lines"], current_period)
    cf_df = _lines_to_df(cf_stmt["lines"], current_period)

    is_df.to_sql("statements_income", engine, if_exists="replace", index=False)
    bs_df.to_sql("statements_balance_sheet", engine, if_exists="replace", index=False)
    cf_df.to_sql("statements_cash_flow", engine, if_exists="replace", index=False)
    log.info(f"  ✓ statements_income          {len(is_df):>4} rows")
    log.info(f"  ✓ statements_balance_sheet   {len(bs_df):>4} rows")
    log.info(f"  ✓ statements_cash_flow       {len(cf_df):>4} rows")

    ratios_flat = pd.DataFrame([
        {"period": current_period, "category": cat, "ratio": name, "value": val}
        for cat in ["liquidity", "leverage", "profitability", "efficiency"]
        for name, val in ratios[cat].items()
    ])
    ratios_flat.to_sql("statements_ratios", engine, if_exists="replace", index=False)
    log.info(f"  ✓ statements_ratios          {len(ratios_flat):>4} rows")

    # ── Build & save the full 24-month ratio trend (for Phase 5 charts) ─
    log.info("── BUILD 24-MONTH RATIO TREND ────────────────────────")
    trend = build_ratio_trend(tb, ob)
    trend_path = REPORTS / "ratio_trend.csv"
    trend.to_csv(trend_path, index=False)
    trend.to_sql("ratio_trend", engine, if_exists="replace", index=False)
    log.info(f"  ✓ {trend_path.name}  ({len(trend)} periods)")

    # ── Headline summary across all periods (for Phase 5 / quick reference) ─
    log.info("── BUILD HEADLINE SUMMARY (all periods) ──────────────")
    summary_rows = []
    for period in SIMULATION["periods"]:
        ni = get_net_income(tb, period)
        bs_p = build_balance_sheet_with_yoy(tb, ob, period)
        r_p = compute_ratios_with_yoy(tb, ob, period)
        summary_rows.append({
            "period": period,
            "net_income": ni,
            "total_assets": bs_p["total_assets"],
            "total_liabilities": bs_p["total_liabilities"],
            "total_equity": bs_p["total_equity"],
            "current_ratio": r_p["headline"]["current_ratio"],
            "debt_to_equity": r_p["headline"]["debt_to_equity"],
            "operating_margin_pct": r_p["headline"]["operating_margin_pct"],
        })
    summary_path = REPORTS / "statements_summary.json"
    with open(summary_path, "w") as f:
        json.dump({
            "generated_at": start.isoformat(),
            "current_period": current_period,
            "company": COMPANY,
            "periods": summary_rows,
        }, f, indent=2, default=str)
    log.info(f"  ✓ {summary_path.name}")

    # ── Done ────────────────────────────────────────────────────────────
    elapsed = (datetime.now() - start).total_seconds()
    log.info("=" * 58)
    log.info(f"  STATEMENT GENERATION COMPLETE  ({elapsed:.2f}s)")
    log.info(f"  Current period:    {current_period}")
    log.info(f"  Net Income:        ${is_stmt['net_income']:,.2f}")
    log.info(f"  Total Assets:      ${bs_stmt['total_assets']:,.2f}")
    log.info(f"  Balance Sheet:     {'✓ BALANCED' if bs_stmt['is_balanced'] else '✗ OUT OF BALANCE'}")
    log.info(f"  Cash Flow:         {'✓ TIES OUT' if cf_stmt['ties_to_balance_sheet'] else '✗ DOES NOT TIE'}")
    log.info(f"  Reports written:   {len(reports)} text files → reports/")
    log.info("=" * 58)

    return {
        "income_statement": is_stmt,
        "balance_sheet": bs_stmt,
        "cash_flow": cf_stmt,
        "ratios": ratios,
        "trend": trend,
    }


if __name__ == "__main__":
    run_statements()

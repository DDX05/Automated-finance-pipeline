"""
run_reconciliation.py
=====================
Phase 3 — Orchestration

Reads gl_entries and bank_transactions from finance.db, runs the
matching engine PER PERIOD (so date-window logic stays meaningful
near month boundaries), and writes:

  Tables (finance.db):
    - recon_matches            — every matched GL↔Bank pair
    - recon_unmatched_gl        — GL cash entries with no bank match
    - recon_unmatched_bank      — bank entries with no GL match
    - recon_period_summary      — per-period match-rate KPIs
    - recon_cash_position       — bank-vs-book reconciliation statements
    - exception_log             — APPENDED with RECON_* exception codes

  Files (data/reconciliation/):
    - recon_matches.csv
    - recon_unmatched_gl.csv
    - recon_unmatched_bank.csv
    - recon_period_summary.csv
    - cash_position_statements.txt   (human-readable, one per period)
    - exception_log.csv              (overwritten with combined log)

Run:
    python src/reconciliation/run_reconciliation.py
"""

import sys
import logging
from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from config.pipeline_config import DB_PATH, DATA_RECON, SIMULATION, RECONCILIATION
from src.reconciliation.bank_reconciliation import reconcile, ReconciliationResult
from src.reconciliation.reconciliation_report import (
    build_period_summary,
    build_reconciliation_exceptions,
    build_cash_position_series,
    format_cash_position_statement,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(ROOT / "reconciliation_run.log", mode="w"),
    ],
)
log = logging.getLogger("recon")


def run_reconciliation():
    start = datetime.now()
    log.info("=" * 58)
    log.info("  FINANCE PIPELINE — BANK RECONCILIATION  (Phase 3)")
    log.info(f"  Run date: {start.strftime('%Y-%m-%d %H:%M:%S')}")
    log.info("=" * 58)

    engine = create_engine(f"sqlite:///{DB_PATH}")

    # ── Load source tables ────────────────────────────────────────────
    log.info("── LOAD ─────────────────────────────────────────────")
    gl   = pd.read_sql("SELECT * FROM gl_entries", engine)
    bank = pd.read_sql("SELECT * FROM bank_transactions", engine)
    gl["date"]               = pd.to_datetime(gl["date"])
    bank["transaction_date"] = pd.to_datetime(bank["transaction_date"])
    gl["is_clean"] = gl["is_clean"].astype(bool)
    log.info(f"  GL cash rows (acct 1001, clean): "
             f"{((gl['account_code']=='1001') & gl['is_clean']).sum():,}")
    log.info(f"  Bank rows total:                 {len(bank):,}")

    # ── Run reconciliation PER PERIOD ────────────────────────────────
    log.info("── MATCH (per period) ───────────────────────────────")
    periods = SIMULATION["periods"]

    all_matched, all_unmatched_gl, all_unmatched_bank = [], [], []

    for period in periods:
        result = reconcile(gl, bank, period=period)
        n_match = len(result.matched_df)
        n_ugl   = len(result.unmatched_gl_df)
        n_ubank = len(result.unmatched_bank_df)

        if n_match or n_ugl or n_ubank:
            log.info(f"  {period}:  matched={n_match:>3}  "
                     f"unmatched_gl={n_ugl:>2}  unmatched_bank={n_ubank:>2}")

        if not result.matched_df.empty:
            all_matched.append(result.matched_df)
        if not result.unmatched_gl_df.empty:
            all_unmatched_gl.append(result.unmatched_gl_df)
        if not result.unmatched_bank_df.empty:
            all_unmatched_bank.append(result.unmatched_bank_df)

    matched_df        = pd.concat(all_matched, ignore_index=True) if all_matched else pd.DataFrame()
    unmatched_gl_df   = pd.concat(all_unmatched_gl, ignore_index=True) if all_unmatched_gl else pd.DataFrame()
    unmatched_bank_df = pd.concat(all_unmatched_bank, ignore_index=True) if all_unmatched_bank else pd.DataFrame()

    # ── Validation: how did the matcher do vs the hidden ground truth? ─
    if not matched_df.empty:
        validation_acc = matched_df["_validation_correct"].mean() * 100
        wrong = matched_df[~matched_df["_validation_correct"]]
        log.info("── VALIDATION (hidden ground truth) ─────────────────")
        log.info(f"  Matcher accuracy: {validation_acc:.1f}% "
                 f"({matched_df['_validation_correct'].sum()}/{len(matched_df)} correct)")
        if not wrong.empty:
            log.info(f"  {len(wrong)} pairing(s) matched a *different* GL row than the "
                     f"bank entry actually mirrored — usually identical amounts on the same date.")

    # ── Build reporting layers ───────────────────────────────────────
    log.info("── REPORTING ─────────────────────────────────────────")

    period_summary = build_period_summary(matched_df, unmatched_gl_df, unmatched_bank_df, periods)
    log.info(f"  Period summary built: {len(period_summary)} periods")

    recon_exceptions = build_reconciliation_exceptions(
        unmatched_gl_df, unmatched_bank_df, matched_df,
        RECONCILIATION["large_tx_threshold"],
    )
    log.info(f"  Reconciliation exceptions: {len(recon_exceptions)}")
    if not recon_exceptions.empty:
        for code, cnt in recon_exceptions["exception_code"].value_counts().items():
            log.info(f"    {code:<28} {cnt}")

    # Cash position statements — full 24-period running series
    ob = pd.read_sql("SELECT * FROM opening_balances", engine)
    opening_cash = float(ob.loc[ob["account_code"] == "1001", "opening_balance"].iloc[0])
    log.info(f"  Opening cash balance (2022-12): ${opening_cash:,.2f}")

    cash_position_df = build_cash_position_series(
        gl, bank, unmatched_gl_df, unmatched_bank_df, periods, opening_cash
    )
    cash_positions = cash_position_df.to_dict("records")

    n_reconciled = cash_position_df["is_reconciled"].sum() if not cash_position_df.empty else 0
    log.info(f"  Cash position statements: {len(cash_position_df)} periods, "
             f"{n_reconciled} fully reconciled to $0.00")

    # ── Write to DB ───────────────────────────────────────────────────
    log.info("── LOAD TO DB ────────────────────────────────────────")

    # Drop validation-only columns before persisting (they're for the
    # console log only — a real bank feed wouldn't have gl_journal_ref)
    matched_persist = matched_df.drop(
        columns=["_gl_journal_ref_actual", "_validation_correct"], errors="ignore"
    )

    tables = {
        "recon_matches":          matched_persist,
        "recon_unmatched_gl":     unmatched_gl_df,
        "recon_unmatched_bank":   unmatched_bank_df,
        "recon_period_summary":   period_summary,
        "recon_cash_position":    cash_position_df,
    }
    for name, df in tables.items():
        if df.empty:
            log.info(f"  ⚠ {name:<25} empty — skipped")
            continue
        df.to_sql(name, engine, if_exists="replace", index=False)
        log.info(f"  ✓ {name:<25} {len(df):>5,} rows")

    # ── Merge reconciliation exceptions into exception_log ───────────
    log.info("── EXCEPTION LOG MERGE ───────────────────────────────")
    try:
        existing_exc = pd.read_sql("SELECT * FROM exception_log", engine)
    except Exception:
        existing_exc = pd.DataFrame()

    # Remove any prior RECON_* rows so re-runs don't duplicate
    if not existing_exc.empty and "exception_code" in existing_exc.columns:
        existing_exc = existing_exc[~existing_exc["exception_code"].astype(str).str.startswith("RECON_")]

    if not recon_exceptions.empty:
        recon_exceptions = recon_exceptions.copy()
        recon_exceptions["logged_at"] = datetime.now().isoformat()

    combined = pd.concat([existing_exc, recon_exceptions], ignore_index=True) if not recon_exceptions.empty else existing_exc

    if not combined.empty:
        combined.to_sql("exception_log", engine, if_exists="replace", index=False)
        DATA_RECON.mkdir(parents=True, exist_ok=True)
        combined.to_csv(DATA_RECON / "exception_log.csv", index=False)
        log.info(f"  ✓ exception_log: {len(combined)} total rows "
                 f"({len(existing_exc)} prior + {len(recon_exceptions)} new RECON_*)")

    # ── Write flat files ──────────────────────────────────────────────
    DATA_RECON.mkdir(parents=True, exist_ok=True)
    for name, df in tables.items():
        if df.empty:
            continue
        out_df = df.drop(columns=["_gl_journal_ref_actual", "_validation_correct"], errors="ignore")
        out_df.to_csv(DATA_RECON / f"{name.replace('recon_', '')}.csv", index=False)
    log.info(f"  ✓ CSVs written to {DATA_RECON}/")

    # Human-readable cash position statements
    stmt_path = DATA_RECON / "cash_position_statements.txt"
    with open(stmt_path, "w") as f:
        for stmt in cash_positions:
            f.write(format_cash_position_statement(stmt))
            f.write("\n\n")
    log.info(f"  ✓ Cash position statements → {stmt_path.name}")

    # Refresh views to include recon data
    with engine.connect() as conn:
        conn.execute(text("""
            CREATE VIEW IF NOT EXISTS v_recon_exceptions AS
            SELECT exception_code, COUNT(*) as count, source
            FROM exception_log
            WHERE source = 'RECONCILIATION'
            GROUP BY exception_code
            ORDER BY count DESC
        """))
        conn.commit()

    # ── Summary ───────────────────────────────────────────────────────
    elapsed = (datetime.now() - start).total_seconds()
    overall = {
        "total_gl_cash_entries":   len(matched_df) + len(unmatched_gl_df),
        "total_bank_entries":      len(matched_df) + len(unmatched_bank_df),
        "matched_pairs":           len(matched_df),
        "unmatched_gl":            len(unmatched_gl_df),
        "unmatched_bank":          len(unmatched_bank_df),
    }
    overall["gl_match_rate_pct"] = round(
        100 * overall["matched_pairs"] / overall["total_gl_cash_entries"], 2
    ) if overall["total_gl_cash_entries"] else 0.0
    overall["bank_match_rate_pct"] = round(
        100 * overall["matched_pairs"] / overall["total_bank_entries"], 2
    ) if overall["total_bank_entries"] else 0.0

    log.info("=" * 58)
    log.info(f"  RECONCILIATION COMPLETE  ({elapsed:.2f}s)")
    log.info(f"  GL cash entries:    {overall['total_gl_cash_entries']:,}  "
             f"→ matched {overall['matched_pairs']:,} ({overall['gl_match_rate_pct']}%)")
    log.info(f"  Bank entries:       {overall['total_bank_entries']:,}  "
             f"→ matched {overall['matched_pairs']:,} ({overall['bank_match_rate_pct']}%)")
    log.info(f"  Unmatched GL:       {overall['unmatched_gl']}  (deposits in transit / outstanding checks)")
    log.info(f"  Unmatched Bank:     {overall['unmatched_bank']}  (fees / interest / NSF / unrecorded items)")
    if not matched_df.empty:
        log.info(f"  Match-tier breakdown: {matched_df['match_tier'].value_counts().to_dict()}")
        log.info(f"  Matcher validation accuracy: {matched_df['_validation_correct'].mean()*100:.1f}%")
    log.info(f"  Periods fully reconciled to $0.00: {n_reconciled}/{len(cash_position_df)}")
    log.info("=" * 58)

    return {
        "matched_df": matched_df,
        "unmatched_gl_df": unmatched_gl_df,
        "unmatched_bank_df": unmatched_bank_df,
        "period_summary": period_summary,
        "cash_position_df": cash_position_df,
        "overall": overall,
    }


if __name__ == "__main__":
    run_reconciliation()

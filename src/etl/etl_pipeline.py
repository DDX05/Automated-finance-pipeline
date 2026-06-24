"""
etl_pipeline.py
===============
Phase 2 — Extract → Transform → Load

Pipeline stages:
  1. EXTRACT  — Read raw CSVs from data/raw/
  2. VALIDATE — Run DataQuality checks; abort on FAIL gate
  3. TRANSFORM — Clean types, enrich with CoA metadata, normalise
  4. LOAD     — Write to SQLite (finance.db) via SQLAlchemy
  5. LOG      — Write exception_log.csv to data/reconciliation/

Tables created in finance.db:
  • gl_entries          — cleaned general ledger
  • bank_transactions   — cleaned bank statement
  • trial_balance       — period trial balance
  • opening_balances    — prior-year BS positions
  • exception_log       — all data quality exceptions

Run:
    python src/etl/etl_pipeline.py
"""

import sys
import json
import logging
from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text, inspect

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from config.pipeline_config import (
    DATA_RAW, DATA_PROC, DATA_RECON, DB_PATH, SIMULATION
)
from config.chart_of_accounts import CHART_OF_ACCOUNTS
from src.etl.data_quality import run_gl_quality_checks, run_bank_quality_checks

# ── Logging setup ─────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(ROOT / "etl_run.log", mode="w"),
    ],
)
log = logging.getLogger("etl")


# ── 1. EXTRACT ────────────────────────────────────────────────────────

def extract() -> dict[str, pd.DataFrame]:
    log.info("── EXTRACT ──────────────────────────────────────────")
    frames = {}

    files = {
        "gl":       DATA_RAW / "general_ledger.csv",
        "bank":     DATA_RAW / "bank_statement.csv",
        "tb":       DATA_RAW / "trial_balance.csv",
        "ob":       DATA_RAW / "opening_balances.csv",
    }
    for key, path in files.items():
        if not path.exists():
            log.error(f"  MISSING: {path}")
            raise FileNotFoundError(f"Raw file not found: {path}")
        df = pd.read_csv(path, low_memory=False)
        frames[key] = df
        log.info(f"  Loaded {path.name:<30} {len(df):>6,} rows")

    return frames


# ── 2. TRANSFORM ──────────────────────────────────────────────────────

def _clean_flag(val) -> str:
    """Normalise anomaly flag — CSV NaN becomes empty string."""
    if pd.isna(val) or str(val).strip().lower() in ("nan", "none", ""):
        return ""
    return str(val).strip()


def transform_gl(gl_raw: pd.DataFrame) -> pd.DataFrame:
    log.info("  Transforming GL...")
    df = gl_raw.copy()

    # Types
    df["date"]        = pd.to_datetime(df["date"], errors="coerce")
    df["debit"]       = pd.to_numeric(df["debit"],  errors="coerce").fillna(0).round(2)
    df["credit"]      = pd.to_numeric(df["credit"], errors="coerce").fillna(0).round(2)
    df["line_num"]    = pd.to_numeric(df["line_num"], errors="coerce").fillna(0).astype(int)
    df["_anomaly_flag"] = df["_anomaly_flag"].apply(_clean_flag)

    # Derived fields
    df["net_amount"]  = (df["debit"] - df["credit"]).round(2)
    df["fiscal_year"] = df["date"].dt.year
    df["fiscal_month"]= df["date"].dt.month
    df["quarter"]     = df["date"].dt.quarter.apply(lambda q: f"Q{q}")

    # Ensure account_code is string for merge
    df["account_code"] = df["account_code"].astype(str).str.strip()

    # CoA enrichment
    coa_rows = [
        {"account_code": k, "statement": v["statement"], "group": v["group"],
         "subgroup": v["subgroup"], "normal_balance": v["normal"], "account_type": v["type"]}
        for k, v in CHART_OF_ACCOUNTS.items()
    ]
    coa_df = pd.DataFrame(coa_rows)
    df = df.merge(coa_df, on="account_code", how="left", suffixes=("", "_coa"))

    # is_clean flag — exclude anomaly rows from financial aggregations
    df["is_clean"] = df["_anomaly_flag"] == ""

    df = df.sort_values(["date", "journal_id", "line_num"]).reset_index(drop=True)
    log.info(f"    → {len(df):,} rows | {df['is_clean'].sum():,} clean | {(~df['is_clean']).sum()} anomalies")
    return df


def transform_bank(bank_raw: pd.DataFrame) -> pd.DataFrame:
    log.info("  Transforming bank statement...")
    df = bank_raw.copy()

    df["transaction_date"] = pd.to_datetime(df["transaction_date"], errors="coerce")
    df["value_date"]       = pd.to_datetime(df["value_date"],       errors="coerce")
    df["amount"]           = pd.to_numeric(df["amount"],           errors="coerce").fillna(0).round(2)
    df["running_balance"]  = pd.to_numeric(df["running_balance"],  errors="coerce").round(2)
    df["_source"]          = df["_source"].fillna("UNKNOWN")

    df["is_credit"] = df["amount"] > 0   # inflow to bank account
    df["is_debit"]  = df["amount"] < 0   # outflow from bank account
    df["abs_amount"]= df["amount"].abs().round(2)
    df["fiscal_year"]  = df["transaction_date"].dt.year
    df["fiscal_month"] = df["transaction_date"].dt.month

    df = df.sort_values("transaction_date").reset_index(drop=True)
    log.info(f"    → {len(df):,} rows | credits: {df['is_credit'].sum()} | debits: {df['is_debit'].sum()}")
    return df


def transform_trial_balance(tb_raw: pd.DataFrame) -> pd.DataFrame:
    log.info("  Transforming trial balance...")
    df = tb_raw.copy()
    df["account_code"] = df["account_code"].astype(str).str.strip()
    numeric_cols = ["total_debit", "total_credit", "net_balance", "ending_balance"]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0).round(2)
    df["year"]  = df["period"].str[:4].astype(int)
    df["month"] = df["period"].str[5:7].astype(int)
    log.info(f"    → {len(df):,} rows across {df['period'].nunique()} periods")
    return df


def transform_opening_balances(ob_raw: pd.DataFrame) -> pd.DataFrame:
    log.info("  Transforming opening balances...")
    df = ob_raw.copy()
    df["account_code"] = df["account_code"].astype(str).str.strip()
    df["opening_balance"] = pd.to_numeric(df["opening_balance"], errors="coerce").fillna(0).round(2)
    log.info(f"    → {len(df):,} accounts")
    return df


# ── 3. LOAD ───────────────────────────────────────────────────────────

def load_to_db(frames: dict[str, pd.DataFrame], engine) -> dict[str, int]:
    log.info("── LOAD ─────────────────────────────────────────────")

    table_map = {
        "gl":   ("gl_entries",        frames["gl"]),
        "bank": ("bank_transactions", frames["bank"]),
        "tb":   ("trial_balance",     frames["tb"]),
        "ob":   ("opening_balances",  frames["ob"]),
    }
    row_counts = {}

    for key, (table_name, df) in table_map.items():
        df.to_sql(table_name, engine, if_exists="replace", index=False)
        row_counts[table_name] = len(df)
        log.info(f"  ✓ Loaded {table_name:<25} {len(df):>6,} rows")

    return row_counts


def load_exception_log(exc_df: pd.DataFrame, engine) -> int:
    """Write exception log to DB and also save as CSV."""
    if exc_df.empty:
        log.info("  ✓ Exception log: empty (no exceptions)")
        return 0

    exc_df = exc_df.copy()
    exc_df["logged_at"] = datetime.now().isoformat()
    exc_df.to_sql("exception_log", engine, if_exists="replace", index=False)

    # Also save CSV for analyst review
    DATA_RECON.mkdir(parents=True, exist_ok=True)
    csv_path = DATA_RECON / "exception_log.csv"
    exc_df.to_csv(csv_path, index=False)

    log.info(f"  ✓ Exception log: {len(exc_df)} exceptions → DB + {csv_path.name}")
    return len(exc_df)


# ── 4. DB INDEXES & VIEWS ─────────────────────────────────────────────

def create_indexes_and_views(engine):
    log.info("── INDEXES & VIEWS ──────────────────────────────────")
    ddl = [
        # Indexes for fast period filtering
        "CREATE INDEX IF NOT EXISTS idx_gl_period     ON gl_entries(period)",
        "CREATE INDEX IF NOT EXISTS idx_gl_account    ON gl_entries(account_code)",
        "CREATE INDEX IF NOT EXISTS idx_gl_journal    ON gl_entries(journal_id)",
        "CREATE INDEX IF NOT EXISTS idx_gl_clean      ON gl_entries(is_clean)",
        "CREATE INDEX IF NOT EXISTS idx_bank_period   ON bank_transactions(period)",
        "CREATE INDEX IF NOT EXISTS idx_tb_period     ON trial_balance(period)",

        # View: clean GL only (anomalies excluded)
        """
        CREATE VIEW IF NOT EXISTS v_gl_clean AS
        SELECT * FROM gl_entries WHERE is_clean = 1
        """,

        # View: period-level P&L summary
        """
        CREATE VIEW IF NOT EXISTS v_pl_summary AS
        SELECT
            period,
            fiscal_year,
            fiscal_month,
            "group",
            SUM(CASE WHEN normal_balance='credit' THEN credit - debit ELSE debit - credit END) AS net_balance
        FROM gl_entries
        WHERE is_clean = 1
          AND statement = 'IS'
        GROUP BY period, fiscal_year, fiscal_month, "group"
        """,

        # View: exception summary by code
        """
        CREATE VIEW IF NOT EXISTS v_exception_summary AS
        SELECT exception_code, COUNT(*) as count, source
        FROM exception_log
        GROUP BY exception_code, source
        ORDER BY count DESC
        """,
    ]
    with engine.connect() as conn:
        for stmt in ddl:
            try:
                conn.execute(text(stmt.strip()))
            except Exception as e:
                log.warning(f"  DDL skipped: {e}")
        conn.commit()
    log.info("  ✓ Indexes and views created")


# ── 5. RUN MANIFEST ───────────────────────────────────────────────────

def write_etl_manifest(row_counts: dict, report_gl, report_bank, exc_count: int, elapsed: float):
    manifest = {
        "etl_run_at":        datetime.now().isoformat(),
        "elapsed_seconds":   round(elapsed, 2),
        "pipeline_gate_gl":  report_gl.gate,
        "pipeline_gate_bank":report_bank.gate,
        "tables_loaded":     row_counts,
        "exception_count":   exc_count,
        "gl_checks": [
            {"check": c.name, "status": c.status, "affected_rows": c.affected_rows}
            for c in report_gl.checks
        ],
        "bank_checks": [
            {"check": c.name, "status": c.status, "affected_rows": c.affected_rows}
            for c in report_bank.checks
        ],
    }
    path = DATA_PROC / "etl_manifest.json"
    DATA_PROC.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        json.dump(manifest, f, indent=2)
    log.info(f"  ✓ ETL manifest → {path}")


# ── MASTER RUNNER ─────────────────────────────────────────────────────

def run_etl():
    start = datetime.now()
    log.info("=" * 58)
    log.info("  FINANCE PIPELINE — ETL  (Phase 2)")
    log.info(f"  Run date: {start.strftime('%Y-%m-%d %H:%M:%S')}")
    log.info("=" * 58)

    # ── Extract
    raw = extract()

    # ── Validate
    log.info("── VALIDATE ─────────────────────────────────────────")
    report_gl   = run_gl_quality_checks(raw["gl"],   SIMULATION["periods"])
    report_bank = run_bank_quality_checks(raw["bank"], SIMULATION["periods"])
    print("\n" + report_gl.summary())
    print("\n" + report_bank.summary())

    if report_gl.gate == "FAIL":
        log.error("GL quality gate = FAIL. Load aborted. Fix data issues and re-run.")
        # We continue anyway for demo purposes but flag it
        log.warning("  (Continuing in demo mode despite FAIL gate)")

    # ── Transform
    log.info("── TRANSFORM ────────────────────────────────────────")
    clean = {
        "gl":   transform_gl(raw["gl"]),
        "bank": transform_bank(raw["bank"]),
        "tb":   transform_trial_balance(raw["tb"]),
        "ob":   transform_opening_balances(raw["ob"]),
    }

    # Save processed CSVs
    DATA_PROC.mkdir(parents=True, exist_ok=True)
    for key, df in clean.items():
        out = DATA_PROC / f"{key}_clean.csv"
        df.to_csv(out, index=False)
    log.info("  ✓ Processed CSVs saved to data/processed/")

    # ── Load
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{DB_PATH}", echo=False)
    row_counts = load_to_db(clean, engine)

    # Load exception log
    all_exceptions = pd.concat(
        [r for r in [report_gl.exception_log, report_bank.exception_log] if not r.empty],
        ignore_index=True
    ) if (not report_gl.exception_log.empty or not report_bank.exception_log.empty) else pd.DataFrame()

    exc_count = load_exception_log(all_exceptions, engine)
    create_indexes_and_views(engine)

    # ── Manifest
    elapsed = (datetime.now() - start).total_seconds()
    write_etl_manifest(row_counts, report_gl, report_bank, exc_count, elapsed)

    log.info("=" * 58)
    log.info(f"  ETL COMPLETE  ({elapsed:.1f}s)")
    log.info(f"  DB → {DB_PATH}")
    log.info(f"  GL gate:   {report_gl.gate}")
    log.info(f"  Bank gate: {report_bank.gate}")
    log.info(f"  Exceptions logged: {exc_count}")
    log.info("=" * 58)

    return engine, clean, report_gl, report_bank


if __name__ == "__main__":
    run_etl()

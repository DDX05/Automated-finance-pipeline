"""
data_quality.py
===============
Runs structural and business-logic validation on raw ERP extracts
BEFORE they are loaded into the database.

Returns a DataQualityReport with:
  - pass/fail per check
  - row-level exceptions with anomaly codes
  - overall pipeline gate (PASS / WARN / FAIL)

Used by etl_pipeline.py — if gate == FAIL the load is aborted.
"""

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from config.chart_of_accounts import CHART_OF_ACCOUNTS
from config.pipeline_config import RECONCILIATION


# ── Report structures ─────────────────────────────────────────────────

@dataclass
class QualityCheck:
    name: str
    status: Literal["PASS", "WARN", "FAIL"]
    message: str
    affected_rows: int = 0
    details: list = field(default_factory=list)


@dataclass
class DataQualityReport:
    checks: list[QualityCheck] = field(default_factory=list)
    exception_log: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def gate(self) -> Literal["PASS", "WARN", "FAIL"]:
        statuses = [c.status for c in self.checks]
        if "FAIL" in statuses:
            return "FAIL"
        if "WARN" in statuses:
            return "WARN"
        return "PASS"

    @property
    def failed_checks(self):
        return [c for c in self.checks if c.status == "FAIL"]

    @property
    def warned_checks(self):
        return [c for c in self.checks if c.status == "WARN"]

    def summary(self) -> str:
        lines = [
            "=" * 58,
            f"  DATA QUALITY REPORT  |  Gate: {self.gate}",
            "=" * 58,
        ]
        for c in self.checks:
            icon = {"PASS": "✓", "WARN": "⚠", "FAIL": "✗"}[c.status]
            lines.append(f"  {icon} [{c.status:<4}]  {c.name}")
            if c.affected_rows:
                lines.append(f"           → {c.affected_rows} rows affected")
            lines.append(f"           {c.message}")
        lines.append("=" * 58)
        return "\n".join(lines)


# ── Individual checks ─────────────────────────────────────────────────

def check_required_columns(df: pd.DataFrame, required: list[str], name: str) -> QualityCheck:
    missing = [c for c in required if c not in df.columns]
    if missing:
        return QualityCheck(
            name=f"{name}: Required columns present",
            status="FAIL",
            message=f"Missing columns: {missing}",
            affected_rows=len(df),
        )
    return QualityCheck(
        name=f"{name}: Required columns present",
        status="PASS",
        message=f"All {len(required)} required columns found",
    )


def check_no_nulls_in_key_fields(df: pd.DataFrame, key_cols: list[str], name: str) -> tuple[QualityCheck, pd.DataFrame]:
    exceptions = []
    for col in key_cols:
        if col not in df.columns:
            continue
        null_rows = df[df[col].isna()].copy()
        if not null_rows.empty:
            null_rows["exception_code"] = f"NULL_{col.upper()}"
            null_rows["exception_detail"] = f"Null value in required field '{col}'"
            exceptions.append(null_rows)

    if exceptions:
        exc_df = pd.concat(exceptions, ignore_index=True)
        return QualityCheck(
            name=f"{name}: No nulls in key fields",
            status="WARN",
            message=f"Null values found in: {key_cols}",
            affected_rows=len(exc_df),
        ), exc_df
    return QualityCheck(
        name=f"{name}: No nulls in key fields",
        status="PASS",
        message="No null values in key fields",
    ), pd.DataFrame()


def check_gl_balance(gl: pd.DataFrame) -> tuple[QualityCheck, pd.DataFrame]:
    """
    Every journal_id must have total_debits == total_credits.
    Tolerance: $0.01 (rounding).
    """
    clean = gl[gl["_anomaly_flag"].fillna("") == ""].copy()
    jrnl = clean.groupby("journal_id").agg(
        total_dr=("debit", "sum"),
        total_cr=("credit", "sum"),
    ).reset_index()
    jrnl["imbalance"] = (jrnl["total_dr"] - jrnl["total_cr"]).abs().round(2)
    unbalanced = jrnl[jrnl["imbalance"] > 0.01].copy()

    # Also flag the injected anomalies
    injected = gl[gl["_anomaly_flag"].fillna("").str.contains("UNBALANCED")].copy()
    all_unbal = pd.concat([
        unbalanced.rename(columns={"journal_id": "reference"}),
        injected[["journal_id"]].rename(columns={"journal_id": "reference"})
    ], ignore_index=True)
    all_unbal["exception_code"]   = "UNBALANCED_JOURNAL"
    all_unbal["exception_detail"] = all_unbal.get("imbalance", pd.Series(dtype=float)).apply(
        lambda x: f"Imbalance of ${x:,.2f}" if pd.notna(x) else "Injected unbalanced entry"
    )

    if not unbalanced.empty or not injected.empty:
        total = len(unbalanced) + len(injected)
        return QualityCheck(
            name="GL: Journal entries balanced (DR = CR)",
            status="FAIL",
            message=f"{total} unbalanced journal(s) detected",
            affected_rows=total,
            details=unbalanced["journal_id"].tolist(),
        ), all_unbal
    return QualityCheck(
        name="GL: Journal entries balanced (DR = CR)",
        status="PASS",
        message=f"All {len(jrnl):,} journal entries balance to $0.00",
    ), pd.DataFrame()


def check_valid_account_codes(gl: pd.DataFrame) -> tuple[QualityCheck, pd.DataFrame]:
    """All account_code values must exist in the Chart of Accounts."""
    valid_codes = set(CHART_OF_ACCOUNTS.keys())
    invalid_mask = ~gl["account_code"].astype(str).isin(valid_codes)
    invalid_rows = gl[invalid_mask].copy()
    invalid_rows["exception_code"]   = "INVALID_ACCOUNT_CODE"
    invalid_rows["exception_detail"] = "Account code not in Chart of Accounts: " + invalid_rows["account_code"].astype(str)

    if not invalid_rows.empty:
        return QualityCheck(
            name="GL: Valid account codes",
            status="FAIL",
            message=f"{len(invalid_rows)} rows reference non-existent account codes",
            affected_rows=len(invalid_rows),
            details=invalid_rows["account_code"].unique().tolist(),
        ), invalid_rows
    return QualityCheck(
        name="GL: Valid account codes",
        status="PASS",
        message=f"All account codes validated against CoA ({len(valid_codes)} codes)",
    ), pd.DataFrame()


def check_duplicate_transactions(gl: pd.DataFrame) -> tuple[QualityCheck, pd.DataFrame]:
    """Flag rows that are exact duplicates on key financial fields."""
    dup_cols = ["date", "account_code", "debit", "credit", "description"]
    available = [c for c in dup_cols if c in gl.columns]
    dupes = gl[gl.duplicated(subset=available, keep="first")].copy()
    dupes["exception_code"]   = "DUPLICATE_TRANSACTION"
    dupes["exception_detail"] = "Exact duplicate of an earlier GL row on: " + ", ".join(available)

    # Also include injected duplicates
    injected_dups = gl[gl["_anomaly_flag"].fillna("") == "DUPLICATE"].copy()
    injected_dups["exception_code"]   = "DUPLICATE_TRANSACTION"
    injected_dups["exception_detail"] = "Injected duplicate (anomaly flag)"

    all_dups = pd.concat([dupes, injected_dups], ignore_index=True).drop_duplicates(subset=["gl_row_id"])

    if not all_dups.empty:
        return QualityCheck(
            name="GL: No duplicate transactions",
            status="WARN",
            message=f"{len(all_dups)} potential duplicate rows detected",
            affected_rows=len(all_dups),
        ), all_dups
    return QualityCheck(
        name="GL: No duplicate transactions",
        status="PASS",
        message="No duplicate transactions found",
    ), pd.DataFrame()


def check_large_round_amounts(gl: pd.DataFrame, threshold: float) -> tuple[QualityCheck, pd.DataFrame]:
    """Flag transactions above threshold with suspiciously round amounts."""
    amounts = gl["debit"].clip(lower=0) + gl["credit"].clip(lower=0)
    large   = amounts > threshold
    # Round = divisible by 1000 with no cents
    is_round = (amounts % 1000 == 0) & (amounts > 0)
    flagged  = gl[large & is_round].copy()
    flagged["exception_code"]   = "LARGE_ROUND_AMOUNT"
    flagged["exception_detail"] = "Amount exceeds $" + f"{threshold:,.0f}" + " and is a round number — manual review required"

    if not flagged.empty:
        return QualityCheck(
            name="GL: Large round-number transactions",
            status="WARN",
            message=f"{len(flagged)} large round-number transaction(s) flagged for review",
            affected_rows=len(flagged),
        ), flagged
    return QualityCheck(
        name="GL: Large round-number transactions",
        status="PASS",
        message=f"No suspiciously large round-number transactions found",
    ), pd.DataFrame()


def check_date_range(df: pd.DataFrame, date_col: str, periods: list[str], name: str) -> QualityCheck:
    """Dates must fall within the expected simulation periods."""
    min_date = pd.Timestamp(periods[0] + "-01")
    max_date = pd.Period(periods[-1], "M").to_timestamp("D", "E")  # last day of last month
    dates    = pd.to_datetime(df[date_col], errors="coerce")
    out_of_range = df[(dates < min_date) | (dates > max_date)]

    if not out_of_range.empty:
        return QualityCheck(
            name=f"{name}: Dates within expected range",
            status="WARN",
            message=f"{len(out_of_range)} rows outside [{periods[0]}, {periods[-1]}]",
            affected_rows=len(out_of_range),
        )
    return QualityCheck(
        name=f"{name}: Dates within expected range",
        status="PASS",
        message=f"All dates within expected period range",
    )


def check_no_missing_approvers(gl: pd.DataFrame) -> tuple[QualityCheck, pd.DataFrame]:
    """Journal entries must have an approved_by value (governance control)."""
    missing = gl[gl["approved_by"].fillna("").str.strip() == ""].copy()
    missing["exception_code"]   = "MISSING_APPROVER"
    missing["exception_detail"] = "Journal entry has no approver — segregation of duties violation"

    if not missing.empty:
        return QualityCheck(
            name="GL: All entries have approvers",
            status="WARN",
            message=f"{len(missing)} entries missing approver (SOD control failure)",
            affected_rows=len(missing),
        ), missing
    return QualityCheck(
        name="GL: All entries have approvers",
        status="PASS",
        message="All journal entries have an approved_by value",
    ), pd.DataFrame()


# ── Master runner ─────────────────────────────────────────────────────

def run_gl_quality_checks(gl: pd.DataFrame, periods: list[str]) -> DataQualityReport:
    report   = DataQualityReport()
    all_excs = []

    GL_REQUIRED_COLS = [
        "gl_row_id", "journal_id", "line_num", "date", "period",
        "account_code", "account_name", "debit", "credit",
        "description", "journal_type", "posted_by", "approved_by",
    ]

    # 1. Required columns
    report.checks.append(check_required_columns(gl, GL_REQUIRED_COLS, "GL"))

    # 2. Nulls in key fields
    chk, exc = check_no_nulls_in_key_fields(gl, ["journal_id", "account_code", "debit", "credit", "date"], "GL")
    report.checks.append(chk)
    if not exc.empty:
        exc["source"] = "GL"
        all_excs.append(exc[["gl_row_id", "exception_code", "exception_detail"]].assign(source="GL") if "gl_row_id" in exc.columns else exc)

    # 3. Journal balance
    chk, exc = check_gl_balance(gl)
    report.checks.append(chk)
    if not exc.empty:
        all_excs.append(exc.assign(source="GL")[["exception_code", "exception_detail", "source"]])

    # 4. Valid account codes
    chk, exc = check_valid_account_codes(gl)
    report.checks.append(chk)
    if not exc.empty and "gl_row_id" in exc.columns:
        all_excs.append(exc[["gl_row_id", "exception_code", "exception_detail"]].assign(source="GL"))

    # 5. Duplicates
    chk, exc = check_duplicate_transactions(gl)
    report.checks.append(chk)
    if not exc.empty and "gl_row_id" in exc.columns:
        all_excs.append(exc[["gl_row_id", "exception_code", "exception_detail"]].assign(source="GL"))

    # 6. Large round amounts
    chk, exc = check_large_round_amounts(gl, RECONCILIATION["large_tx_threshold"])
    report.checks.append(chk)
    if not exc.empty and "gl_row_id" in exc.columns:
        all_excs.append(exc[["gl_row_id", "exception_code", "exception_detail"]].assign(source="GL"))

    # 7. Date range
    report.checks.append(check_date_range(gl, "date", periods, "GL"))

    # 8. Missing approvers
    chk, exc = check_no_missing_approvers(gl)
    report.checks.append(chk)
    if not exc.empty and "gl_row_id" in exc.columns:
        all_excs.append(exc[["gl_row_id", "exception_code", "exception_detail"]].assign(source="GL"))

    # Compile exception log
    if all_excs:
        report.exception_log = pd.concat(all_excs, ignore_index=True).drop_duplicates()

    return report


def run_bank_quality_checks(bank: pd.DataFrame, periods: list[str]) -> DataQualityReport:
    report = DataQualityReport()
    BANK_REQUIRED = ["bank_row_id", "bank_ref", "transaction_date", "amount", "description"]

    report.checks.append(check_required_columns(bank, BANK_REQUIRED, "Bank"))

    chk, exc = check_no_nulls_in_key_fields(bank, ["bank_ref", "transaction_date", "amount"], "Bank")
    report.checks.append(chk)

    report.checks.append(check_date_range(bank, "transaction_date", periods, "Bank"))

    # Check for duplicate bank refs
    dup_refs = bank[bank.duplicated(subset=["bank_ref"], keep=False)].copy()
    if not dup_refs.empty:
        report.checks.append(QualityCheck(
            name="Bank: Unique transaction references",
            status="WARN",
            message=f"{len(dup_refs)} duplicate bank reference numbers",
            affected_rows=len(dup_refs),
        ))
    else:
        report.checks.append(QualityCheck(
            name="Bank: Unique transaction references",
            status="PASS",
            message="All bank_ref values are unique",
        ))

    return report

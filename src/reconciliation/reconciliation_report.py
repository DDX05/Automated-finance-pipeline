"""
reconciliation_report.py
========================
Builds analyst-facing reconciliation outputs from a ReconciliationResult:

  - Per-period summary table (match rate, outstanding items, $ value)
  - Detailed exception rows formatted for the exception_log
  - "Bank vs Book" cash position reconciliation (the classic
    month-end reconciliation statement: bank balance per statement,
    +/- outstanding items, = adjusted balance, vs GL cash balance)

All functions are pure — they take dataframes in and return
dataframes out. Orchestration & file writing lives in
run_reconciliation.py.
"""

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

CASH_ACCOUNT_CODE = "1001"


# ── Per-period summary ─────────────────────────────────────────────────

def build_period_summary(matched_df: pd.DataFrame,
                          unmatched_gl_df: pd.DataFrame,
                          unmatched_bank_df: pd.DataFrame,
                          periods: list[str]) -> pd.DataFrame:
    """
    One row per period:
      matched_count, unmatched_gl_count, unmatched_bank_count,
      match_rate_pct, unmatched_gl_value, unmatched_bank_value,
      net_outstanding (the $ impact still to be booked/cleared)
    """
    rows = []
    for period in periods:
        m  = matched_df[matched_df["period"] == period] if not matched_df.empty else pd.DataFrame()
        ug = unmatched_gl_df[unmatched_gl_df["period"] == period] if not unmatched_gl_df.empty else pd.DataFrame()
        ub = unmatched_bank_df[unmatched_bank_df["period"] == period] if not unmatched_bank_df.empty else pd.DataFrame()

        total_gl   = len(m) + len(ug)
        total_bank = len(m) + len(ub)

        rows.append({
            "period":               period,
            "matched_count":        len(m),
            "unmatched_gl_count":   len(ug),
            "unmatched_bank_count": len(ub),
            "match_rate_gl_pct":    round(100 * len(m) / total_gl, 1) if total_gl else 100.0,
            "match_rate_bank_pct":  round(100 * len(m) / total_bank, 1) if total_bank else 100.0,
            "unmatched_gl_value":   round(ug["net_amount"].sum(), 2) if not ug.empty else 0.0,
            "unmatched_bank_value": round(ub["amount"].sum(), 2) if not ub.empty else 0.0,
            "avg_confidence":       round(m["confidence"].mean(), 1) if not m.empty else None,
            "weak_matches":         int((m["match_tier"] == "AMOUNT").sum()) if not m.empty else 0,
        })

    df = pd.DataFrame(rows)
    df["net_outstanding"] = (df["unmatched_gl_value"] - df["unmatched_bank_value"]).round(2)
    return df


# ── Exception log integration ──────────────────────────────────────────

def build_reconciliation_exceptions(unmatched_gl_df: pd.DataFrame,
                                     unmatched_bank_df: pd.DataFrame,
                                     matched_df: pd.DataFrame,
                                     large_tx_threshold: float) -> pd.DataFrame:
    """
    Convert reconciliation findings into rows matching the
    exception_log schema used by data_quality.py:
      exception_code, exception_detail, source, period, [gl_row_id|bank_row_id]
    """
    exc_rows = []

    # Unmatched GL — books say cash moved, bank disagrees
    for _, r in unmatched_gl_df.iterrows():
        code = "RECON_DEPOSIT_IN_TRANSIT" if r["net_amount"] > 0 else "RECON_OUTSTANDING_CHECK"
        exc_rows.append({
            "gl_row_id":        r["gl_row_id"],
            "bank_row_id":      None,
            "period":           r["period"],
            "exception_code":   code,
            "exception_detail": f"{r['notes']} | Journal {r['journal_id']} | Amount ${r['net_amount']:,.2f} | Date {r['date'].date()}",
            "amount":           r["net_amount"],
            "source":           "RECONCILIATION",
        })

    # Unmatched Bank — bank shows movement, books don't
    for _, r in unmatched_bank_df.iterrows():
        code = "RECON_UNRECORDED_BANK_ITEM"
        if r["_source"] == "BANK_ONLY_NSF":
            code = "RECON_NSF_ITEM"
        elif r["transaction_type"] == "Bank Fee":
            code = "RECON_UNRECORDED_FEE"
        elif r["transaction_type"] == "Interest Credit":
            code = "RECON_UNRECORDED_INTEREST"

        exc_rows.append({
            "gl_row_id":        None,
            "bank_row_id":      r["bank_row_id"],
            "period":           r["period"],
            "exception_code":   code,
            "exception_detail": f"{r['notes']} | Ref {r['bank_ref']} | Amount ${r['amount']:,.2f} | Date {r['transaction_date'].date()}",
            "amount":           r["amount"],
            "source":           "RECONCILIATION",
        })

    # Weak (AMOUNT-tier) matches and any large matched transaction → review flags
    if not matched_df.empty:
        weak = matched_df[matched_df["match_tier"] == "AMOUNT"]
        for _, r in weak.iterrows():
            exc_rows.append({
                "gl_row_id":        r["gl_row_id"],
                "bank_row_id":      r["bank_row_id"],
                "period":           r["period"],
                "exception_code":   "RECON_WEAK_MATCH",
                "exception_detail": f"Matched on amount/date but description similarity only {r['desc_score']:.0f}/100 "
                                     f"(GL: '{r['gl_description']}' vs Bank: '{r['bank_description']}') — verify manually",
                "amount":           r["gl_amount"],
                "source":           "RECONCILIATION",
            })

        large = matched_df[matched_df["gl_amount"].abs() > large_tx_threshold]
        for _, r in large.iterrows():
            exc_rows.append({
                "gl_row_id":        r["gl_row_id"],
                "bank_row_id":      r["bank_row_id"],
                "period":           r["period"],
                "exception_code":   "RECON_LARGE_TRANSACTION",
                "exception_detail": f"Reconciled transaction exceeds review threshold (${large_tx_threshold:,.0f}): "
                                     f"${r['gl_amount']:,.2f} — {r['gl_description']}",
                "amount":           r["gl_amount"],
                "source":           "RECONCILIATION",
            })

    if not exc_rows:
        return pd.DataFrame(columns=[
            "gl_row_id", "bank_row_id", "period", "exception_code",
            "exception_detail", "amount", "source"
        ])

    return pd.DataFrame(exc_rows)


# ── Bank-vs-Book cash position statement ───────────────────────────────

def build_cash_position_series(gl: pd.DataFrame,
                                bank: pd.DataFrame,
                                unmatched_gl_df: pd.DataFrame,
                                unmatched_bank_df: pd.DataFrame,
                                periods: list[str],
                                opening_cash_balance: float) -> pd.DataFrame:
    """
    Build the full bank-reconciliation-statement series across all
    periods using a CUMULATIVE adjustment model.

    Why cumulative: "Balance per Bank" and "Balance per Books" are each
    running totals (opening balance + cumulative period sums) that only
    ever see ONE side of every transaction — by definition, a row
    unmatched on the GL side was NEVER added to the bank-side cumulative
    total, and a row unmatched on the bank side was NEVER added to the
    GL-side cumulative total. The gap such a row creates therefore
    persists in every subsequent period's comparison, not just the
    period it originated in. The month-end statement must back out the
    FULL cumulative effect of every permanent reconciling item raised in
    this period or any prior period:

        Balance per Bank (period close, per statement)            X
        +/- ALL deposits-in-transit / outstanding checks
            originated THIS period or earlier, still uncleared      adj_bank
        = Adjusted Bank Balance                                     A

        Balance per Books (cumulative GL cash + opening)            Y
        +/- ALL unrecorded bank credits/debits
            originated THIS period or earlier, still unjournaled    adj_book
        = Adjusted Book Balance                                     B

        A should equal B for every period. Difference = error.

    In this simulation every "permanent" item is in fact permanent (the
    generator drops it entirely rather than delaying it), so the
    cumulative adjustment is simply the running sum of per-period
    originations — but expressing it this way is what makes the model
    correct in general, including for real data where some items DO
    clear in a later period (they would then drop out of the running
    sum for that later period).
    """
    ugl  = unmatched_gl_df.copy()   if not unmatched_gl_df.empty   else pd.DataFrame(columns=["period", "net_amount"])
    ubank = unmatched_bank_df.copy() if not unmatched_bank_df.empty else pd.DataFrame(columns=["period", "amount"])

    gl_cash_clean = gl[(gl["account_code"] == CASH_ACCOUNT_CODE) & (gl["is_clean"] == True)].copy()

    rows = []
    cumulative_gl_net   = 0.0
    cumulative_bank_amt = 0.0
    cum_deposits_in_transit = 0.0
    cum_outstanding_checks  = 0.0
    cum_unrecorded_credits  = 0.0
    cum_unrecorded_debits   = 0.0

    for period in periods:
        # ── Bank side ──────────────────────────────────────────────
        # NOTE: balance_per_bank is derived as opening + cumulative sum
        # of bank.amount BY PERIOD, mirroring how balance_per_books is
        # derived from GL — NOT from the bank's stored running_balance
        # column. running_balance is an order-dependent cumsum computed
        # at generation time; same-day transactions can be ordered
        # differently after a CSV/DB round-trip (sort is stable but the
        # tie-order on disk need not match the generator's in-memory
        # order), which silently perturbs running_balance by the netted
        # amount of every same-day pair that swapped position. A
        # period-bucketed cumulative sum is order-independent within
        # each period and gives a balance that is directly comparable to
        # balance_per_books, which is computed the same way.
        period_bank = bank[bank["period"] == period]
        cumulative_bank_amt = round(cumulative_bank_amt + period_bank["amount"].sum(), 2)
        balance_per_bank = round(opening_cash_balance + cumulative_bank_amt, 2)

        # Add THIS period's originations to the running cumulative totals
        ugl_p  = ugl[ugl["period"] == period] if not ugl.empty else pd.DataFrame(columns=["net_amount"])
        cum_deposits_in_transit += round(ugl_p[ugl_p["net_amount"] > 0]["net_amount"].sum(), 2) if not ugl_p.empty else 0.0
        cum_outstanding_checks  += round(-ugl_p[ugl_p["net_amount"] < 0]["net_amount"].sum(), 2) if not ugl_p.empty else 0.0

        adjusted_bank = round(balance_per_bank + cum_deposits_in_transit - cum_outstanding_checks, 2)

        # ── Book side ──────────────────────────────────────────────
        period_gl = gl_cash_clean[gl_cash_clean["period"] == period]
        cumulative_gl_net = round(cumulative_gl_net + period_gl["net_amount"].sum(), 2)
        balance_per_books = round(opening_cash_balance + cumulative_gl_net, 2)

        ubank_p = ubank[ubank["period"] == period] if not ubank.empty else pd.DataFrame(columns=["amount"])
        cum_unrecorded_credits += round(ubank_p[ubank_p["amount"] > 0]["amount"].sum(), 2) if not ubank_p.empty else 0.0
        cum_unrecorded_debits  += round(-ubank_p[ubank_p["amount"] < 0]["amount"].sum(), 2) if not ubank_p.empty else 0.0

        adjusted_book = round(balance_per_books + cum_unrecorded_credits - cum_unrecorded_debits, 2)

        difference = round(adjusted_bank - adjusted_book, 2)

        rows.append({
            "period":                period,
            "balance_per_bank":      round(balance_per_bank, 2),
            "deposits_in_transit":   round(cum_deposits_in_transit, 2),
            "outstanding_checks":    round(cum_outstanding_checks, 2),
            "adjusted_bank_balance": adjusted_bank,
            "balance_per_books":     balance_per_books,
            "unrecorded_credits":    round(cum_unrecorded_credits, 2),
            "unrecorded_debits":     round(cum_unrecorded_debits, 2),
            "adjusted_book_balance": adjusted_book,
            "difference":            difference,
            "is_reconciled":         abs(difference) < 0.01,
        })

    return pd.DataFrame(rows)


def format_cash_position_statement(stmt: dict, currency: str = "$") -> str:
    """Render the cash position statement as plain text (accounting style)."""
    def fmt(x, paren_negative=True):
        x = round(x, 2) + 0.0  # normalise -0.0 to 0.0
        if x < 0 and paren_negative:
            return f"({currency}{abs(x):,.2f})"
        return f"{currency}{x:,.2f}"

    lines = [
        f"BANK RECONCILIATION STATEMENT — {stmt['period']}",
        "=" * 56,
        "",
        f"{'Balance per Bank Statement':<40} {fmt(stmt['balance_per_bank']):>15}",
        f"{'  Add: Deposits in transit':<40} {fmt(stmt['deposits_in_transit']):>15}",
        f"{'  Less: Outstanding checks':<40} {fmt(-stmt['outstanding_checks']):>15}",
        "-" * 56,
        f"{'Adjusted Bank Balance':<40} {fmt(stmt['adjusted_bank_balance']):>15}",
        "",
        f"{'Balance per Books (GL Cash)':<40} {fmt(stmt['balance_per_books']):>15}",
        f"{'  Add: Unrecorded bank credits':<40} {fmt(stmt['unrecorded_credits']):>15}",
        f"{'  Less: Unrecorded bank debits':<40} {fmt(-stmt['unrecorded_debits']):>15}",
        "-" * 56,
        f"{'Adjusted Book Balance':<40} {fmt(stmt['adjusted_book_balance']):>15}",
        "",
        "=" * 56,
        f"{'Difference (should be $0.00)':<40} {fmt(stmt['difference']):>15}",
        f"{'Status':<40} {'✓ RECONCILED' if stmt['is_reconciled'] else '✗ EXCEPTION — investigate':>15}",
    ]
    return "\n".join(lines)

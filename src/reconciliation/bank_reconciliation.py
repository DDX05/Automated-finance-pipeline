"""
bank_reconciliation.py
======================
Phase 3 — Automated Bank Reconciliation

Matches GL cash-account (1001) entries against bank statement
transactions using a layered strategy:

  Tier 1 — EXACT match    : same date, amount within $0.01, exact description
  Tier 2 — STRONG match   : date within ±N days, amount within $0.01,
                             fuzzy description score >= cutoff
  Tier 3 — AMOUNT match   : date within ±N days, amount within $0.01,
                             description score below cutoff (weak match,
                             flagged for review)
  UNMATCHED               : no candidate found within tolerance

Outputs:
  - matched pairs (GL row ↔ bank row) with match tier + confidence score
  - unmatched GL entries  (in books, not at bank — e.g. outstanding checks/deposits)
  - unmatched bank entries (at bank, not in books — e.g. bank fees, interest, NSF)
  - summary statistics per period

This module is matching-engine only. Reporting/export lives in
reconciliation_report.py; orchestration lives in run_reconciliation.py.
"""

import sys
from pathlib import Path
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from rapidfuzz import fuzz

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from config.pipeline_config import RECONCILIATION

CASH_ACCOUNT_CODE = "1001"


@dataclass
class MatchResult:
    """One matched GL↔Bank pair, or an unmatched record on either side."""
    gl_row_id:    object = None
    bank_row_id:  object = None
    match_tier:   str    = "UNMATCHED"   # EXACT | STRONG | AMOUNT | UNMATCHED_GL | UNMATCHED_BANK
    confidence:   float  = 0.0           # 0-100
    date_delta_days: int = None
    amount_delta: float  = None
    desc_score:   float  = None
    notes:        str    = ""


@dataclass
class ReconciliationResult:
    matches: list = field(default_factory=list)
    matched_df:        pd.DataFrame = field(default_factory=pd.DataFrame)
    unmatched_gl_df:   pd.DataFrame = field(default_factory=pd.DataFrame)
    unmatched_bank_df: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def summary(self) -> dict:
        total_gl   = len(self.matched_df) + len(self.unmatched_gl_df)
        total_bank = len(self.matched_df) + len(self.unmatched_bank_df)
        tier_counts = self.matched_df["match_tier"].value_counts().to_dict() if not self.matched_df.empty else {}
        return {
            "total_gl_cash_entries":   total_gl,
            "total_bank_entries":      total_bank,
            "matched_pairs":           len(self.matched_df),
            "match_rate_gl_pct":       round(100 * len(self.matched_df) / total_gl, 2) if total_gl else 0.0,
            "match_rate_bank_pct":     round(100 * len(self.matched_df) / total_bank, 2) if total_bank else 0.0,
            "tier_breakdown":          tier_counts,
            "unmatched_gl_count":      len(self.unmatched_gl_df),
            "unmatched_bank_count":    len(self.unmatched_bank_df),
            "unmatched_gl_value":      round(self.unmatched_gl_df["net_amount"].sum(), 2) if not self.unmatched_gl_df.empty else 0.0,
            "unmatched_bank_value":    round(self.unmatched_bank_df["amount"].sum(), 2) if not self.unmatched_bank_df.empty else 0.0,
        }


# ── Candidate scoring ─────────────────────────────────────────────────

def _score_pair(gl_row: pd.Series, bank_row: pd.Series, date_window: int) -> MatchResult | None:
    """
    Score a single GL↔Bank candidate pair. Returns None if outside
    the amount tolerance (hard filter) — date window is applied by
    the caller before this function is reached.
    """
    amount_tol = RECONCILIATION["amount_tolerance"]
    cutoff     = RECONCILIATION["fuzzy_match_cutoff"]

    gl_amount   = round(gl_row["net_amount"], 2)     # debit - credit (signed)
    bank_amount = round(bank_row["amount"], 2)       # signed: + inflow, - outflow

    # GL cash debit (inflow) should match a positive bank amount, and vice versa
    amount_delta = round(abs(gl_amount - bank_amount), 2)
    if amount_delta > amount_tol:
        return None  # hard fail — amounts must match within tolerance

    date_delta = abs((bank_row["transaction_date"] - gl_row["date"]).days)
    if date_delta > date_window:
        return None  # outside the matching window

    desc_score = fuzz.token_sort_ratio(
        str(gl_row["description"]).lower(),
        str(bank_row["description"]).lower(),
    )

    # Tier assignment
    if date_delta == 0 and amount_delta == 0 and desc_score >= 98:
        tier = "EXACT"
    elif desc_score >= cutoff:
        tier = "STRONG"
    else:
        tier = "AMOUNT"

    # Confidence: weighted blend — amount exactness dominates, then date proximity, then text
    amount_score = 100.0  # already within tolerance by construction
    date_score   = max(0.0, 100.0 - (date_delta / max(date_window, 1)) * 40.0)
    confidence   = round(0.45 * amount_score + 0.25 * date_score + 0.30 * desc_score, 2)

    return MatchResult(
        gl_row_id=gl_row["gl_row_id"],
        bank_row_id=bank_row["bank_row_id"],
        match_tier=tier,
        confidence=confidence,
        date_delta_days=date_delta,
        amount_delta=amount_delta,
        desc_score=round(desc_score, 2),
        notes="" if tier != "AMOUNT" else f"Description similarity {desc_score:.0f} below cutoff {cutoff} — review",
    )


# ── Greedy bipartite matcher ──────────────────────────────────────────

def _greedy_match(gl_cash: pd.DataFrame, bank: pd.DataFrame, date_window: int) -> list[MatchResult]:
    """
    For every GL cash row, find all bank candidates within the amount
    tolerance and date window, score them, and greedily assign the
    highest-confidence pairing first — each side can only be used once.

    Greedy-by-global-confidence (not greedy-by-GL-row-order) avoids a
    common bug where an early GL row "steals" the best match for a
    later row that has no other candidates.
    """
    candidates: list[MatchResult] = []

    # Pre-bucket bank rows by rounded amount for an O(n) lookup instead
    # of O(n*m) — buckets of $1 are fine since tolerance is $0.01.
    bank_by_bucket: dict[int, list[int]] = {}
    for idx, row in bank.iterrows():
        bucket = int(round(row["amount"]))
        bank_by_bucket.setdefault(bucket, []).append(idx)
        # also register neighbouring buckets to catch tolerance-edge cases
        bank_by_bucket.setdefault(bucket - 1, []).append(idx)
        bank_by_bucket.setdefault(bucket + 1, []).append(idx)

    for _, gl_row in gl_cash.iterrows():
        bucket = int(round(gl_row["net_amount"]))
        bank_idxs = set(bank_by_bucket.get(bucket, []))
        for b_idx in bank_idxs:
            bank_row = bank.loc[b_idx]
            result = _score_pair(gl_row, bank_row, date_window)
            if result is not None:
                candidates.append(result)

    # Sort all candidates by confidence descending → greedily assign
    candidates.sort(key=lambda r: r.confidence, reverse=True)

    used_gl:   set = set()
    used_bank: set = set()
    final_matches: list[MatchResult] = []

    for cand in candidates:
        if cand.gl_row_id in used_gl or cand.bank_row_id in used_bank:
            continue
        used_gl.add(cand.gl_row_id)
        used_bank.add(cand.bank_row_id)
        final_matches.append(cand)

    return final_matches


# ── Main entry point ───────────────────────────────────────────────────

def reconcile(gl: pd.DataFrame, bank: pd.DataFrame, period: str | None = None) -> ReconciliationResult:
    """
    Run reconciliation for a single period (or all periods if period=None).

    Parameters
    ----------
    gl   : full GL dataframe (gl_entries table)
    bank : full bank dataframe (bank_transactions table)
    period : 'YYYY-MM' string, or None to reconcile everything at once
    """
    date_window = RECONCILIATION["date_window_days"]

    # Filter to cash account, clean rows only, optional period filter
    gl_cash = gl[(gl["account_code"] == CASH_ACCOUNT_CODE) & (gl["is_clean"] == True)].copy()
    bank_f  = bank.copy()

    if period:
        gl_cash = gl_cash[gl_cash["period"] == period]
        bank_f  = bank_f[bank_f["period"] == period]

    # Ensure datetime types (sqlite round-trips can yield strings)
    gl_cash["date"]             = pd.to_datetime(gl_cash["date"])
    bank_f["transaction_date"]  = pd.to_datetime(bank_f["transaction_date"])

    gl_cash = gl_cash.reset_index(drop=True)
    bank_f  = bank_f.reset_index(drop=True)

    matches = _greedy_match(gl_cash, bank_f, date_window)

    matched_gl_ids   = {m.gl_row_id   for m in matches}
    matched_bank_ids = {m.bank_row_id for m in matches}

    unmatched_gl   = gl_cash[~gl_cash["gl_row_id"].isin(matched_gl_ids)].copy()
    unmatched_bank = bank_f[~bank_f["bank_row_id"].isin(matched_bank_ids)].copy()

    # Tag unmatched reasons for the report
    unmatched_gl["match_tier"]   = "UNMATCHED_GL"
    unmatched_gl["notes"]        = unmatched_gl.apply(_unmatched_gl_note, axis=1)
    unmatched_bank["match_tier"] = "UNMATCHED_BANK"
    unmatched_bank["notes"]      = unmatched_bank.apply(_unmatched_bank_note, axis=1)

    # Build matched_df by joining GL + Bank rows for each MatchResult
    matched_df = _build_matched_df(matches, gl_cash, bank_f)

    return ReconciliationResult(
        matches=matches,
        matched_df=matched_df,
        unmatched_gl_df=unmatched_gl,
        unmatched_bank_df=unmatched_bank,
    )


def _unmatched_gl_note(row: pd.Series) -> str:
    if row["net_amount"] > 0:
        return "Deposit/inflow recorded in GL with no corresponding bank receipt — possible deposit in transit"
    return "Payment recorded in GL with no corresponding bank debit — possible outstanding check"


def _unmatched_bank_note(row: pd.Series) -> str:
    if row["_source"] == "BANK_ONLY_NSF":
        return "NSF / returned item — requires journal entry to record in books"
    if row["transaction_type"] in ("Bank Fee",):
        return "Bank fee not yet recorded in GL — requires journal entry"
    if row["transaction_type"] == "Interest Credit":
        return "Interest income not yet recorded in GL — requires journal entry"
    if row["amount"] > 0:
        return "Bank credit with no GL match — investigate unrecorded receipt"
    return "Bank debit with no GL match — investigate unrecorded payment"


def _build_matched_df(matches: list[MatchResult], gl_cash: pd.DataFrame, bank: pd.DataFrame) -> pd.DataFrame:
    if not matches:
        return pd.DataFrame()

    gl_idx   = gl_cash.set_index("gl_row_id")
    bank_idx = bank.set_index("bank_row_id")

    rows = []
    for m in matches:
        g = gl_idx.loc[m.gl_row_id]
        b = bank_idx.loc[m.bank_row_id]
        rows.append({
            "gl_row_id":        m.gl_row_id,
            "bank_row_id":      m.bank_row_id,
            "match_tier":       m.match_tier,
            "confidence":       m.confidence,
            "date_delta_days":  m.date_delta_days,
            "amount_delta":     m.amount_delta,
            "desc_score":       m.desc_score,
            "notes":            m.notes,
            "period":           g["period"],
            "gl_date":          g["date"],
            "gl_journal_id":    g["journal_id"],
            "gl_amount":        g["net_amount"],
            "gl_description":   g["description"],
            "bank_date":        b["transaction_date"],
            "bank_ref":         b["bank_ref"],
            "bank_amount":      b["amount"],
            "bank_description": b["description"],
            "_gl_journal_ref_actual": b["gl_journal_ref"],  # ground-truth for validation only
            "_validation_correct":    g["journal_id"] == b["gl_journal_ref"],
        })

    return pd.DataFrame(rows).sort_values(["period", "gl_date"]).reset_index(drop=True)

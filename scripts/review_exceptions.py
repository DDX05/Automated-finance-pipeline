"""
review_exceptions.py
====================
EXCEPTION REVIEW SCRIPT — prints a formatted summary of every exception
in the exception_log table, grouped by source and severity.

Run this after the ETL and reconciliation phases to quickly understand
what needs to be investigated before finalising the close.

Usage:
    python scripts/review_exceptions.py

    Filter to a specific period:
    python scripts/review_exceptions.py --period 2024-12

    Show full detail rows (not just summary):
    python scripts/review_exceptions.py --detail
"""

import sys
import argparse
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.pipeline_config import DB_PATH


# Severity mapping — STOP must be fixed before close, REVIEW needs sign-off
SEVERITY = {
    "UNBALANCED_JOURNAL":       ("STOP",   "Journal debits ≠ credits — must fix before close"),
    "INVALID_ACCOUNT_CODE":     ("STOP",   "Account not in Chart of Accounts — fix in source ERP"),
    "DUPLICATE_TRANSACTION":    ("REVIEW", "Possible duplicate posting — verify and void if confirmed"),
    "LARGE_ROUND_AMOUNT":       ("REVIEW", "Large round-number payment — requires CFO sign-off"),
    "MISSING_APPROVER":         ("REVIEW", "No approved_by value — get retrospective approval"),
    "RECON_UNBALANCED_JOURNAL": ("STOP",   "Journal debits ≠ credits — must fix before close"),
    "RECON_DEPOSIT_IN_TRANSIT": ("INFO",   "Cash in GL, not yet at bank — will clear next period"),
    "RECON_OUTSTANDING_CHECK":  ("INFO",   "Payment in GL, cheque not presented — monitor 60+ days"),
    "RECON_UNRECORDED_FEE":     ("ACTION", "Bank fee with no GL entry — post journal: DR Bank Charges / CR Cash"),
    "RECON_UNRECORDED_INTEREST":("ACTION", "Bank interest with no GL entry — post journal: DR Cash / CR Interest Income"),
    "RECON_NSF_ITEM":           ("ACTION", "NSF returned payment — reverse original receipt, notify customer"),
    "RECON_WEAK_MATCH":         ("REVIEW", "Description similarity below threshold — verify manually"),
    "RECON_LARGE_TRANSACTION":  ("REVIEW", "Matched transaction > $50,000 — Controller review required"),
}

SEVERITY_ORDER = {"STOP": 0, "ACTION": 1, "REVIEW": 2, "INFO": 3}
SEVERITY_COLOR = {"STOP": "✗", "ACTION": "→", "REVIEW": "⚠", "INFO": "ℹ"}


def main():
    parser = argparse.ArgumentParser(description="Review pipeline exception log")
    parser.add_argument("--period", type=str, help="Filter to a specific period (YYYY-MM)")
    parser.add_argument("--detail", action="store_true", help="Show individual exception rows")
    args = parser.parse_args()

    if not DB_PATH.exists():
        print(f"\n  ✗ Database not found: {DB_PATH}")
        print("    Run the full pipeline first.")
        sys.exit(1)

    engine = create_engine(f"sqlite:///{DB_PATH}")

    try:
        exc = pd.read_sql("SELECT * FROM exception_log ORDER BY exception_code", engine)
    except Exception as e:
        print(f"\n  ✗ Could not read exception_log: {e}")
        sys.exit(1)

    if exc.empty:
        print("\n  ✓ No exceptions found — clean run.\n")
        sys.exit(0)

    if args.period and "period" in exc.columns:
        exc = exc[exc["period"] == args.period]
        if exc.empty:
            print(f"\n  ✓ No exceptions for period {args.period}.\n")
            sys.exit(0)

    print("")
    print("╔══════════════════════════════════════════════════════╗")
    print("║     EXCEPTION LOG REVIEW                             ║")
    if args.period:
        print(f"║     Period: {args.period:<43}║")
    print("╚══════════════════════════════════════════════════════╝")

    # ── Summary by code ───────────────────────────────────────────────
    summary = exc.groupby("exception_code").size().reset_index(name="count")
    summary["severity"] = summary["exception_code"].map(lambda c: SEVERITY.get(c, ("UNKNOWN", ""))[0])
    summary["description"] = summary["exception_code"].map(lambda c: SEVERITY.get(c, ("", "Unknown exception code"))[1])
    summary["order"] = summary["severity"].map(lambda s: SEVERITY_ORDER.get(s, 99))
    summary = summary.sort_values(["order", "count"], ascending=[True, False])

    print("")
    print("  SUMMARY")
    print(f"  {'─'*56}")
    print(f"  {'Severity':<8} {'Count':<7} {'Exception Code':<32} {'Count'}")
    print(f"  {'─'*56}")

    stop_count = 0
    action_count = 0
    review_count = 0

    for _, row in summary.iterrows():
        icon = SEVERITY_COLOR.get(row["severity"], "?")
        print(f"  {icon} {row['severity']:<6}  {row['count']:<6}  {row['exception_code']:<32}")
        print(f"            {row['description']}")
        if row["severity"] == "STOP":   stop_count += row["count"]
        if row["severity"] == "ACTION": action_count += row["count"]
        if row["severity"] == "REVIEW": review_count += row["count"]

    print(f"  {'─'*56}")
    print(f"  Total: {len(exc)} exceptions  |  STOP: {stop_count}  ACTION: {action_count}  REVIEW: {review_count}")
    print("")

    # ── STOP exceptions — must fix ────────────────────────────────────
    stops = exc[exc["exception_code"].isin(
        [k for k, (s, _) in SEVERITY.items() if s == "STOP"]
    )]
    if not stops.empty:
        print("  ══════════════════════════════════════════════════════")
        print(f"  ✗ STOP — {len(stops)} exception(s) MUST be fixed before close")
        print("  ══════════════════════════════════════════════════════")
        if "exception_detail" in stops.columns:
            for _, row in stops.iterrows():
                print(f"    [{row['exception_code']}]")
                print(f"    {row.get('exception_detail','')}")
                print("")

    # ── Detail view ───────────────────────────────────────────────────
    if args.detail:
        print("  FULL DETAIL")
        print(f"  {'─'*56}")
        for _, row in exc.iterrows():
            print(f"  Code:   {row.get('exception_code','')}")
            if "period" in row: print(f"  Period: {row.get('period','')}")
            print(f"  Detail: {row.get('exception_detail','')}")
            print(f"  Source: {row.get('source','')}")
            print("")

    # ── Recommendation ────────────────────────────────────────────────
    print("  RECOMMENDATION")
    if stop_count > 0:
        print(f"  ✗ DO NOT proceed to statement generation.")
        print(f"    Fix {stop_count} STOP exception(s) in the source ERP and re-run the ETL.")
    elif action_count > 0:
        print(f"  → Post {action_count} journal entry/entries (see ACTION items above).")
        print(f"    Then re-run: python src/reconciliation/run_reconciliation.py")
    else:
        print(f"  ✓ No blocking issues. Proceed to statement generation:")
        print(f"    python src/statements/run_statements.py")
    print("")


if __name__ == "__main__":
    main()

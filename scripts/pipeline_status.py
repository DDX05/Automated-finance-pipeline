"""
pipeline_status.py
==================
STATUS SCRIPT — prints a live dashboard summary of the pipeline's
current state: what data exists, DB contents, latest financial
figures, and reconciliation status.

Run this at any time to see where things stand.

Usage:
    python scripts/pipeline_status.py
"""

import sys
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def fmt(val, decimals=0):
    if val is None: return "—"
    val = round(val, decimals) + 0.0
    if val < 0:
        return f"({abs(val):,.{decimals}f})"
    return f"{val:,.{decimals}f}"


def main():
    print("")
    print("╔══════════════════════════════════════════════════════╗")
    print("║     FINANCE PIPELINE — CURRENT STATUS                ║")
    print(f"║     As of: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}                     ║")
    print("╚══════════════════════════════════════════════════════╝")

    # ── Config ────────────────────────────────────────────────────────
    try:
        from config.pipeline_config import SIMULATION, COMPANY, DB_PATH, DATA_RAW, REPORTS
        print(f"\n  Company:         {COMPANY['name']}")
        print(f"  Current period:  {SIMULATION['current_period']}")
        print(f"  Prior period:    {SIMULATION['prior_period']}")
        print(f"  Prior year:      {SIMULATION['prior_year']}")
    except Exception as e:
        print(f"\n  ✗ Config error: {e}")
        return

    # ── Raw data files ────────────────────────────────────────────────
    print(f"\n  RAW DATA FILES ({DATA_RAW})")
    raw_files = ["general_ledger.csv", "bank_statement.csv",
                 "trial_balance.csv", "opening_balances.csv"]
    for f in raw_files:
        path = DATA_RAW / f
        if path.exists():
            import pandas as pd
            try:
                n = len(pd.read_csv(path))
                size = path.stat().st_size / 1024
                print(f"    ✓ {f:<35} {n:>6,} rows  ({size:.0f} KB)")
            except:
                print(f"    ✓ {f:<35} exists")
        else:
            print(f"    ✗ {f:<35} NOT FOUND — run Phase 1")

    # ── Database ──────────────────────────────────────────────────────
    print(f"\n  DATABASE ({DB_PATH})")
    if not DB_PATH.exists():
        print("    ✗ finance.db does not exist — run Phase 2")
    else:
        try:
            from sqlalchemy import create_engine, text, inspect
            import pandas as pd
            engine = create_engine(f"sqlite:///{DB_PATH}")
            insp   = inspect(engine)
            tables = insp.get_table_names()
            size_mb = DB_PATH.stat().st_size / (1024*1024)
            print(f"    Size: {size_mb:.1f} MB  |  {len(tables)} tables/views")

            key_tables = [
                "gl_entries", "bank_transactions", "exception_log",
                "recon_matches", "recon_period_summary",
                "statements_income", "ratio_trend",
            ]
            with engine.connect() as conn:
                for t in key_tables:
                    if t in tables:
                        n = conn.execute(text(f"SELECT COUNT(*) FROM [{t}]")).scalar()
                        print(f"    ✓ {t:<30} {n:>6,} rows")
                    else:
                        print(f"    ✗ {t:<30} missing")
        except Exception as e:
            print(f"    ✗ DB error: {e}")

    # ── Reconciliation ────────────────────────────────────────────────
    print(f"\n  RECONCILIATION")
    try:
        import pandas as pd
        from sqlalchemy import create_engine
        engine = create_engine(f"sqlite:///{DB_PATH}")
        recon = pd.read_sql("SELECT * FROM recon_period_summary ORDER BY period", engine)
        if recon.empty:
            print("    ✗ No reconciliation data — run Phase 3")
        else:
            avg_match = recon["match_rate_gl_pct"].mean()
            n_clean   = (recon["match_rate_gl_pct"] >= 99.5).sum()
            print(f"    Periods reconciled:  {n_clean}/{len(recon)}")
            print(f"    Avg GL match rate:   {avg_match:.1f}%")
            # Show last 3 periods
            for _, row in recon.tail(3).iterrows():
                flag = "✓" if row["match_rate_gl_pct"] >= 99.5 else "⚠"
                print(f"    {flag} {row['period']}:  matched={int(row['matched_count'])}  "
                      f"unmatched_gl={int(row['unmatched_gl_count'])}  "
                      f"match_rate={row['match_rate_gl_pct']:.1f}%")
    except Exception as e:
        print(f"    ✗ Recon data unavailable: {e}")

    # ── Financial summary ─────────────────────────────────────────────
    print(f"\n  FINANCIAL SUMMARY ({SIMULATION['current_period']})")
    try:
        import pandas as pd
        from sqlalchemy import create_engine
        from src.statements.statement_builder import get_net_income
        from src.statements.ratios import compute_ratios
        from src.statements.balance_sheet import build_balance_sheet

        engine = create_engine(f"sqlite:///{DB_PATH}")
        tb = pd.read_sql("SELECT * FROM trial_balance", engine)
        ob = pd.read_sql("SELECT * FROM opening_balances", engine)

        period = SIMULATION["current_period"]
        ni = get_net_income(tb, period)
        r  = compute_ratios(tb, ob, period)
        bs = build_balance_sheet(tb, ob, period)

        # FY totals
        periods = SIMULATION["periods"]
        fy_year = period[:4]
        fy_ni = sum(get_net_income(tb, p) for p in periods if p.startswith(fy_year))

        print(f"    Net Income (month):  ${fmt(ni)}")
        print(f"    Net Income (FY{fy_year}):  ${fmt(fy_ni)}")
        print(f"    Total Assets:        ${fmt(bs['total_assets'])}")
        print(f"    Total Equity:        ${fmt(bs['total_equity'])}")
        print(f"    Current Ratio:       {r['liquidity']['current_ratio']:.2f}x")
        print(f"    Debt-to-Equity:      {r['leverage']['debt_to_equity']:.2f}x")
        print(f"    Gross Margin:        {r['profitability']['gross_margin_pct']:.1f}%")
        print(f"    Operating Margin:    {r['profitability']['operating_margin_pct']:.1f}%")
        print(f"    DSO:                 {r['efficiency']['days_sales_outstanding']:.1f} days")
        print(f"    DPO:                 {r['efficiency']['days_payable_outstanding']:.1f} days")
        print(f"    BS balanced:         {'✓ YES' if bs['is_balanced'] else '✗ NO'}")
    except Exception as e:
        print(f"    ✗ Financial data unavailable: {e}")

    # ── Reports ───────────────────────────────────────────────────────
    print(f"\n  REPORTS ({REPORTS})")
    period = SIMULATION["current_period"]
    report_files = [
        f"financial_report_{period}.xlsx",
        f"financial_dashboard_{period}.html",
        f"financial_report_{period}.pdf",
        "ratio_trend.csv",
        "statements_summary.json",
    ]
    for f in report_files:
        path = REPORTS / f
        if path.exists():
            size = path.stat().st_size / 1024
            mtime = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
            print(f"    ✓ {f:<45} {size:>6.0f} KB  {mtime}")
        else:
            print(f"    ✗ {f:<45} not generated yet")

    # ── Exception count ───────────────────────────────────────────────
    print(f"\n  EXCEPTIONS")
    try:
        from sqlalchemy import create_engine, text
        engine = create_engine(f"sqlite:///{DB_PATH}")
        with engine.connect() as conn:
            total = conn.execute(text("SELECT COUNT(*) FROM exception_log")).scalar()
            stops = conn.execute(text(
                "SELECT COUNT(*) FROM exception_log WHERE exception_code IN "
                "('UNBALANCED_JOURNAL','INVALID_ACCOUNT_CODE')"
            )).scalar()
        status = "✓ None blocking" if stops == 0 else f"✗ {stops} STOP exceptions — must fix"
        print(f"    Total exceptions: {total}")
        print(f"    Status:           {status}")
        if stops > 0:
            print(f"    → Run: python scripts/review_exceptions.py")
    except Exception as e:
        print(f"    ✗ Exception data unavailable: {e}")

    print("")
    print("  ─────────────────────────────────────────────────────")
    print("  Run 'python scripts/run_full_pipeline.py' to refresh all data.")
    print("")


if __name__ == "__main__":
    main()

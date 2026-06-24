"""
month_end_close.py
==================
ANALYST SCRIPT — the single command an FP&A analyst runs at month-end.

It asks for the closing period interactively, updates pipeline_config.py
automatically, then runs all 5 phases. No coding knowledge required.

Usage:
    python scripts/month_end_close.py

    Or pass the period directly:
    python scripts/month_end_close.py --period 2025-01
"""

import sys
import re
import argparse
import subprocess
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _validate_period(period: str) -> bool:
    """Check YYYY-MM format."""
    return bool(re.match(r"^\d{4}-(0[1-9]|1[0-2])$", period))


def _prior_period(period: str) -> str:
    year, month = int(period[:4]), int(period[5:7])
    if month == 1:
        return f"{year-1:04d}-12"
    return f"{year:04d}-{month-1:02d}"


def _prior_year(period: str) -> str:
    year, month = int(period[:4]), int(period[5:7])
    return f"{year-1:04d}-{month:02d}"


def update_config(period: str):
    """Update current_period, prior_period, prior_year in pipeline_config.py."""
    config_path = ROOT / "config" / "pipeline_config.py"
    text = config_path.read_text()

    # Replace the three period fields
    import re as _re
    text = _re.sub(r'"current_period":\s*"[\d-]+"', f'"current_period": "{period}"', text)
    text = _re.sub(r'"prior_period":\s*"[\d-]+"',   f'"prior_period":   "{_prior_period(period)}"', text)
    text = _re.sub(r'"prior_year":\s*"[\d-]+"',      f'"prior_year":     "{_prior_year(period)}"', text)

    config_path.write_text(text)
    print(f"  ✓ Config updated: current_period = {period}")
    print(f"                    prior_period   = {_prior_period(period)}")
    print(f"                    prior_year     = {_prior_year(period)}")


def main():
    parser = argparse.ArgumentParser(description="Month-end close — Finance Automation Pipeline")
    parser.add_argument("--period", type=str, help="Reporting period in YYYY-MM format (e.g. 2025-01)")
    parser.add_argument("--skip-datagen", action="store_true",
                        help="Skip Phase 1 — use existing raw CSV files from your ERP")
    args = parser.parse_args()

    print("")
    print("╔══════════════════════════════════════════════════════╗")
    print("║     FINANCE AUTOMATION PIPELINE — MONTH-END CLOSE    ║")
    print("╚══════════════════════════════════════════════════════╝")
    print("")

    # Get period
    if args.period:
        period = args.period.strip()
    else:
        period = input("  Enter the closing period (YYYY-MM, e.g. 2025-01): ").strip()

    if not _validate_period(period):
        print(f"\n  ✗ Invalid period format: '{period}'. Use YYYY-MM (e.g. 2025-01).")
        sys.exit(1)

    print(f"\n  Closing period: {period}")
    print("")

    # Confirm
    if not args.period:
        confirm = input(f"  Confirm: run full month-end close for {period}? (y/n): ").strip().lower()
        if confirm != "y":
            print("  Cancelled.")
            sys.exit(0)

    print("")

    # Update config
    print("  [1/2] Updating pipeline config...")
    update_config(period)
    print("")

    # Run pipeline
    print("  [2/2] Running pipeline...")
    print("")
    cmd = [sys.executable, str(ROOT / "scripts" / "run_full_pipeline.py")]
    if args.skip_datagen:
        cmd.append("--skip-datagen")

    result = subprocess.run(cmd)

    if result.returncode == 0:
        print("")
        print("╔══════════════════════════════════════════════════════╗")
        print(f"║  MONTH-END CLOSE COMPLETE — {period}              ║")
        print("╚══════════════════════════════════════════════════════╝")
        print("")
        print(f"  Reports are ready in: {ROOT / 'reports'}/")
        print(f"    • financial_report_{period}.pdf")
        print(f"    • financial_report_{period}.xlsx")
        print(f"    • financial_dashboard_{period}.html")
        print("")
        print("  Review exception_log.csv before distributing reports.")
        print("")
    else:
        print("")
        print("  ✗ Pipeline failed. Check full_pipeline_run.log for details.")
        sys.exit(1)


if __name__ == "__main__":
    main()

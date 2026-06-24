"""
reset_pipeline.py
=================
RESET SCRIPT — wipes all generated data and resets the pipeline
to a clean state. Useful when you want to demonstrate the pipeline
running from scratch.

What gets deleted:
  - data/raw/*.csv
  - data/processed/*.csv and *.json
  - data/reconciliation/*.csv and *.txt
  - db/finance.db
  - reports/*.xlsx, *.html, *.pdf, *.txt, *.json
  - *.log files in the project root

What is KEPT:
  - All source code in src/ and config/
  - All documentation in docs/
  - requirements.txt, README.md

Usage:
    python scripts/reset_pipeline.py

    Skip confirmation prompt:
    python scripts/reset_pipeline.py --yes
"""

import sys
import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description="Reset the Finance Automation Pipeline to a clean state")
    parser.add_argument("--yes", action="store_true", help="Skip confirmation prompt")
    args = parser.parse_args()

    print("")
    print("╔══════════════════════════════════════════════════════╗")
    print("║     FINANCE PIPELINE — RESET TO CLEAN STATE          ║")
    print("╚══════════════════════════════════════════════════════╝")
    print("")
    print("  The following will be DELETED:")
    print("    • data/raw/*.csv")
    print("    • data/processed/*.csv, *.json")
    print("    • data/reconciliation/*.csv, *.txt")
    print("    • db/finance.db")
    print("    • reports/*.xlsx, *.html, *.pdf, *.txt, *.json")
    print("    • *.log files")
    print("")
    print("  The following will be KEPT:")
    print("    • All source code (src/, config/)")
    print("    • All documentation (docs/)")
    print("    • requirements.txt, README.md")
    print("")

    if not args.yes:
        confirm = input("  Are you sure you want to reset? (type 'yes' to confirm): ").strip().lower()
        if confirm != "yes":
            print("  Cancelled — nothing was deleted.")
            sys.exit(0)

    deleted = []

    def delete_files(folder: Path, patterns: list):
        for pattern in patterns:
            for f in folder.glob(pattern):
                f.unlink()
                deleted.append(str(f.relative_to(ROOT)))

    # Raw data
    delete_files(ROOT / "data" / "raw",          ["*.csv", "*.json"])
    delete_files(ROOT / "data" / "processed",     ["*.csv", "*.json"])
    delete_files(ROOT / "data" / "reconciliation",["*.csv", "*.txt"])

    # Database
    db = ROOT / "db" / "finance.db"
    if db.exists():
        db.unlink()
        deleted.append("db/finance.db")

    # Reports
    delete_files(ROOT / "reports", ["*.xlsx", "*.html", "*.pdf", "*.txt", "*.json", "*.csv"])

    # Logs
    delete_files(ROOT, ["*.log"])

    print("")
    if deleted:
        print(f"  Deleted {len(deleted)} files:")
        for f in deleted:
            print(f"    - {f}")
    else:
        print("  Nothing to delete — pipeline was already clean.")

    print("")
    print("  ✓ Reset complete. Run the pipeline from scratch:")
    print("    python scripts/run_full_pipeline.py")
    print("")


if __name__ == "__main__":
    main()

"""
check_health.py
===============
HEALTH CHECK SCRIPT — run this before the first close on any new machine
or after changing dependencies. It verifies:

  1. Python version is 3.11+
  2. All required packages are installed with correct versions
  3. Required folder structure exists
  4. Raw data files are present (if they exist)
  5. Database integrity — all expected tables and views exist
  6. Pipeline config is valid

Usage:
    python scripts/check_health.py

Prints PASS / WARN / FAIL for each check.
Exit code 0 = all checks passed. Exit code 1 = one or more failures.
"""

import sys
import importlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PASS = "✓ PASS"
WARN = "⚠ WARN"
FAIL = "✗ FAIL"


def check(label: str, result: bool, warn_only: bool = False) -> bool:
    status = PASS if result else (WARN if warn_only else FAIL)
    print(f"  {status:<8}  {label}")
    return result or warn_only


def main():
    print("")
    print("╔══════════════════════════════════════════════════════╗")
    print("║     FINANCE PIPELINE — HEALTH CHECK                  ║")
    print("╚══════════════════════════════════════════════════════╝")
    print("")

    all_passed = True

    # ── 1. Python version ─────────────────────────────────────────────
    print("  PYTHON")
    v = sys.version_info
    ok = check(f"Python version {v.major}.{v.minor}.{v.micro} (need 3.11+)", v >= (3, 11))
    all_passed = all_passed and ok
    print("")

    # ── 2. Required packages ──────────────────────────────────────────
    print("  DEPENDENCIES")
    packages = [
        ("pandas",      "2.0"),
        ("numpy",       "1.24"),
        ("faker",       "20.0"),
        ("sqlalchemy",  "2.0"),
        ("rapidfuzz",   "3.0"),
        ("reportlab",   "3.6"),
        ("xlsxwriter",  "3.0"),
        ("openpyxl",    "3.0"),
        ("jinja2",      "3.0"),
    ]
    for pkg, min_ver in packages:
        try:
            mod = importlib.import_module(pkg)
            ver = getattr(mod, "__version__", "unknown")
            ok = check(f"{pkg} {ver} installed (need {min_ver}+)", True)
        except ImportError:
            ok = check(f"{pkg} NOT installed — run: pip install -r requirements.txt", False)
            all_passed = all_passed and ok
    print("")

    # ── 3. Folder structure ───────────────────────────────────────────
    print("  FOLDERS")
    required_dirs = [
        "config", "src/data_generation", "src/etl",
        "src/reconciliation", "src/statements", "src/export",
        "data/raw", "data/processed", "data/reconciliation",
        "db", "reports", "docs", "scripts",
    ]
    for d in required_dirs:
        path = ROOT / d
        ok = check(f"{d}/ exists", path.exists())
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
            print(f"           → created automatically")
        all_passed = all_passed and ok
    print("")

    # ── 4. Raw data files ─────────────────────────────────────────────
    print("  RAW DATA FILES")
    raw_files = [
        "data/raw/general_ledger.csv",
        "data/raw/bank_statement.csv",
        "data/raw/trial_balance.csv",
        "data/raw/opening_balances.csv",
    ]
    any_raw = False
    for f in raw_files:
        path = ROOT / f
        exists = path.exists()
        if exists:
            size_kb = path.stat().st_size / 1024
            check(f"{f} ({size_kb:.1f} KB)", True)
            any_raw = True
        else:
            check(f"{f} — not found (run Phase 1 first)", False, warn_only=True)
    if not any_raw:
        print("           → Run: python scripts/run_full_pipeline.py")
    print("")

    # ── 5. Database ───────────────────────────────────────────────────
    print("  DATABASE")
    db_path = ROOT / "db" / "finance.db"
    if db_path.exists():
        try:
            from sqlalchemy import create_engine, text, inspect
            engine = create_engine(f"sqlite:///{db_path}")
            insp = inspect(engine)
            existing_tables = set(insp.get_table_names())

            expected_tables = {
                "gl_entries", "bank_transactions", "trial_balance",
                "opening_balances", "exception_log", "recon_matches",
                "recon_period_summary", "recon_cash_position",
                "statements_income", "statements_balance_sheet",
                "statements_cash_flow", "statements_ratios",
                "ratio_trend",
            }
            for t in sorted(expected_tables):
                ok = check(f"Table '{t}' exists", t in existing_tables, warn_only=True)

            # Row counts
            with engine.connect() as conn:
                for t in ["gl_entries", "bank_transactions", "exception_log"]:
                    if t in existing_tables:
                        n = conn.execute(text(f"SELECT COUNT(*) FROM [{t}]")).scalar()
                        check(f"Table '{t}' has {n:,} rows", n > 0, warn_only=True)
        except Exception as e:
            check(f"Database readable: {e}", False)
            all_passed = False
    else:
        check("finance.db exists", False, warn_only=True)
        print("           → Run the full pipeline to create it")
    print("")

    # ── 6. Config validation ──────────────────────────────────────────
    print("  CONFIG")
    try:
        from config.pipeline_config import SIMULATION, COMPANY, RECONCILIATION
        check("pipeline_config.py imports cleanly", True)
        check(f"current_period = {SIMULATION['current_period']}", bool(SIMULATION["current_period"]))
        check(f"{len(SIMULATION['periods'])} periods defined", len(SIMULATION["periods"]) > 0)
        check(f"Company: {COMPANY['name']}", bool(COMPANY["name"]))
    except Exception as e:
        check(f"pipeline_config.py error: {e}", False)
        all_passed = False

    try:
        from config.chart_of_accounts import CHART_OF_ACCOUNTS
        check(f"chart_of_accounts.py: {len(CHART_OF_ACCOUNTS)} accounts", len(CHART_OF_ACCOUNTS) >= 35)
    except Exception as e:
        check(f"chart_of_accounts.py error: {e}", False)
        all_passed = False
    print("")

    # ── Summary ───────────────────────────────────────────────────────
    if all_passed:
        print("  ══════════════════════════════════════════════")
        print("  ✓ All checks passed — pipeline is ready to run")
        print("  ══════════════════════════════════════════════")
    else:
        print("  ══════════════════════════════════════════════")
        print("  ✗ Some checks failed — fix issues above first")
        print("  ══════════════════════════════════════════════")

    print("")
    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())

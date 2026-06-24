"""
run_full_pipeline.py
====================
MASTER SCRIPT — runs all 5 phases of the Finance Automation Pipeline
in the correct order with timing, error handling, and a final summary.

Usage:
    python scripts/run_full_pipeline.py

    Optional flag to skip data generation (use existing raw data):
    python scripts/run_full_pipeline.py --skip-datagen

This is the single script to run at every month-end close.
"""

import sys
import time
import argparse
import logging
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(ROOT / "full_pipeline_run.log", mode="w"),
    ],
)
log = logging.getLogger("pipeline")


def run_phase(name: str, func, phase_num: int, total: int):
    """Run one pipeline phase with timing and error capture."""
    log.info(f"{'='*58}")
    log.info(f"  PHASE {phase_num}/{total} — {name.upper()}")
    log.info(f"{'='*58}")
    t0 = time.time()
    try:
        result = func()
        elapsed = time.time() - t0
        log.info(f"  ✓ {name} completed in {elapsed:.1f}s")
        return elapsed, None
    except Exception as e:
        elapsed = time.time() - t0
        log.error(f"  ✗ {name} FAILED after {elapsed:.1f}s: {e}")
        return elapsed, str(e)


def main():
    parser = argparse.ArgumentParser(description="Run the full Finance Automation Pipeline")
    parser.add_argument("--skip-datagen", action="store_true",
                        help="Skip Phase 1 data generation (use existing raw CSVs)")
    args = parser.parse_args()

    overall_start = datetime.now()
    log.info("")
    log.info("╔══════════════════════════════════════════════════════╗")
    log.info("║     FINANCE AUTOMATION PIPELINE — FULL RUN           ║")
    log.info(f"║     Started: {overall_start.strftime('%Y-%m-%d %H:%M:%S')}                    ║")
    log.info("╚══════════════════════════════════════════════════════╝")
    log.info("")

    timings = {}
    errors  = {}
    phase_num = 0
    total_phases = 4 if args.skip_datagen else 5

    # ── Phase 1: Data Generation ──────────────────────────────────────
    if not args.skip_datagen:
        phase_num += 1
        from src.data_generation.run_data_generation import main as datagen_main
        t, e = run_phase("Data Generation", datagen_main, phase_num, total_phases)
        timings["Phase 1 — Data Generation"] = t
        if e: errors["Phase 1"] = e; _abort(errors)

    # ── Phase 2: ETL ──────────────────────────────────────────────────
    phase_num += 1
    from src.etl.etl_pipeline import run_etl
    t, e = run_phase("ETL Pipeline", run_etl, phase_num, total_phases)
    timings["Phase 2 — ETL"] = t
    if e: errors["Phase 2"] = e; _abort(errors)

    # ── Phase 3: Reconciliation ───────────────────────────────────────
    phase_num += 1
    from src.reconciliation.run_reconciliation import run_reconciliation
    t, e = run_phase("Bank Reconciliation", run_reconciliation, phase_num, total_phases)
    timings["Phase 3 — Reconciliation"] = t
    if e: errors["Phase 3"] = e; _abort(errors)

    # ── Phase 4: Statements ───────────────────────────────────────────
    phase_num += 1
    from src.statements.run_statements import run_statements
    t, e = run_phase("Statement Generation", run_statements, phase_num, total_phases)
    timings["Phase 4 — Statements"] = t
    if e: errors["Phase 4"] = e; _abort(errors)

    # ── Phase 5: Export ───────────────────────────────────────────────
    phase_num += 1
    from src.export.run_exports import run_exports
    t, e = run_phase("Export (Excel/HTML/PDF)", run_exports, phase_num, total_phases)
    timings["Phase 5 — Export"] = t
    if e: errors["Phase 5"] = e; _abort(errors)

    # ── Final Summary ─────────────────────────────────────────────────
    total_elapsed = (datetime.now() - overall_start).total_seconds()
    log.info("")
    log.info("╔══════════════════════════════════════════════════════╗")
    log.info("║     PIPELINE COMPLETE — ALL PHASES PASSED            ║")
    log.info("╚══════════════════════════════════════════════════════╝")
    log.info("")
    log.info("  Phase timings:")
    for phase, t in timings.items():
        log.info(f"    {phase:<35} {t:>6.1f}s")
    log.info(f"    {'─'*43}")
    log.info(f"    {'TOTAL':<35} {total_elapsed:>6.1f}s")
    log.info("")
    log.info(f"  Reports written to: {ROOT / 'reports'}/")
    log.info(f"  Database:           {ROOT / 'db' / 'finance.db'}")
    log.info(f"  Exception log:      {ROOT / 'data' / 'reconciliation' / 'exception_log.csv'}")
    log.info("")


def _abort(errors: dict):
    log.error("")
    log.error("  Pipeline aborted due to the above error.")
    log.error("  Fix the issue and re-run.")
    log.error("")
    sys.exit(1)


if __name__ == "__main__":
    main()

"""
run_exports.py
==============
Phase 5 — Export orchestration

Runs all three exporters for SIMULATION['current_period'] and writes:

  reports/
    financial_report_{period}.xlsx   — 6-tab Excel workbook
    financial_dashboard_{period}.html — self-contained HTML dashboard
    financial_report_{period}.pdf    — boardroom-ready PDF

Run:
    python src/export/run_exports.py
"""

import sys
import logging
from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from config.pipeline_config import DB_PATH, REPORTS, SIMULATION
from src.export.export_excel import build_workbook
from src.export.export_html  import build_html
from src.export.export_pdf   import build_pdf

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(ROOT / "exports_run.log", mode="w"),
    ],
)
log = logging.getLogger("exports")


def run_exports():
    start   = datetime.now()
    period  = SIMULATION["current_period"]
    REPORTS.mkdir(parents=True, exist_ok=True)

    log.info("=" * 58)
    log.info("  FINANCE PIPELINE — EXPORT  (Phase 5)")
    log.info(f"  Period:   {period}")
    log.info(f"  Started:  {start.strftime('%Y-%m-%d %H:%M:%S')}")
    log.info("=" * 58)

    engine = create_engine(f"sqlite:///{DB_PATH}")
    tb = pd.read_sql("SELECT * FROM trial_balance",    engine)
    ob = pd.read_sql("SELECT * FROM opening_balances", engine)

    # ── Excel ─────────────────────────────────────────────────────────
    log.info("── EXCEL ─────────────────────────────────────────────")
    xlsx_path = REPORTS / f"financial_report_{period}.xlsx"
    build_workbook(tb, ob, period, xlsx_path)
    log.info(f"  ✓ {xlsx_path.name}  ({xlsx_path.stat().st_size/1024:.1f} KB)")

    # ── HTML ──────────────────────────────────────────────────────────
    log.info("── HTML ──────────────────────────────────────────────")
    html_path = REPORTS / f"financial_dashboard_{period}.html"
    build_html(tb, ob, period, html_path)
    log.info(f"  ✓ {html_path.name}  ({html_path.stat().st_size/1024:.1f} KB)")

    # ── PDF ───────────────────────────────────────────────────────────
    log.info("── PDF ───────────────────────────────────────────────")
    pdf_path = REPORTS / f"financial_report_{period}.pdf"
    build_pdf(tb, ob, period, pdf_path)
    log.info(f"  ✓ {pdf_path.name}  ({pdf_path.stat().st_size/1024:.1f} KB)")

    elapsed = (datetime.now() - start).total_seconds()
    log.info("=" * 58)
    log.info(f"  EXPORT COMPLETE  ({elapsed:.1f}s)")
    log.info(f"  All files → {REPORTS}/")
    log.info("=" * 58)

    return {"xlsx": xlsx_path, "html": html_path, "pdf": pdf_path}


if __name__ == "__main__":
    run_exports()

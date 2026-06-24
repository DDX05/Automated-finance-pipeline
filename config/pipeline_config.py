"""
pipeline_config.py
==================
Central configuration for the finance automation pipeline.
All environment-specific settings live here; import this module
rather than hard-coding values in individual scripts.
"""

from pathlib import Path

# ── Paths ────────────────────────────────────────────────────────────
BASE_DIR   = Path(__file__).resolve().parent.parent
DATA_RAW   = BASE_DIR / "data" / "raw"
DATA_PROC  = BASE_DIR / "data" / "processed"
DATA_RECON = BASE_DIR / "data" / "reconciliation"
DB_PATH    = BASE_DIR / "db" / "finance.db"
REPORTS    = BASE_DIR / "reports"

# ── Company meta ─────────────────────────────────────────────────────
COMPANY = {
    "name":        "Acme Corp Ltd",
    "ticker":      "ACME",
    "currency":    "USD",
    "fiscal_year_end": "December",
    "reporting_standard": "GAAP",   # or "IFRS"
    "auditor":     "PricewaterhouseCoopers LLP",
}

# ── Simulation parameters ─────────────────────────────────────────────
SIMULATION = {
    # Reporting periods to generate (YYYY-MM format)
    "periods": [
        "2023-01", "2023-02", "2023-03", "2023-04",
        "2023-05", "2023-06", "2023-07", "2023-08",
        "2023-09", "2023-10", "2023-11", "2023-12",
        "2024-01", "2024-02", "2024-03", "2024-04",
        "2024-05", "2024-06", "2024-07", "2024-08",
        "2024-09", "2024-10", "2024-11", "2024-12",
    ],
    # Current reporting period (month-end close)
    "current_period": "2024-12",
    "prior_period":   "2024-11",
    "prior_year":     "2023-12",

    # GL transaction counts per period
    "gl_transactions_per_period": 400,

    # Bank statement entries per period
    "bank_entries_per_period": 320,

    # Random seed for reproducibility
    "random_seed": 42,

    # Anomaly injection — deliberately broken entries for testing
    "inject_anomalies": True,
    "anomaly_config": {
        "unbalanced_entries":     5,   # journal entries that don't net to zero
        "duplicate_transactions": 8,   # exact duplicate GL rows
        "missing_bank_matches":   6,   # GL entries with no bank counterpart
        "invalid_account_codes":  3,   # rows with non-existent account codes
        "large_round_amounts":    4,   # suspiciously round large amounts (fraud indicator)
    },
}

# ── Revenue growth model ──────────────────────────────────────────────
GROWTH = {
    "base_monthly_revenue": 2_500_000,   # USD
    "yoy_growth_rate":       0.18,        # 18% YoY
    "seasonality": {                      # multiplicative seasonal factors by month
        1:  0.82, 2:  0.85, 3:  0.95,
        4:  0.98, 5:  1.02, 6:  1.05,
        7:  0.97, 8:  0.99, 9:  1.08,
        10: 1.10, 11: 1.12, 12: 1.30,
    },
    "noise_std": 0.03,   # ±3% random noise on revenue
}

# ── Reconciliation thresholds ─────────────────────────────────────────
RECONCILIATION = {
    "amount_tolerance":    0.01,    # $0.01 — exact match tolerance
    "fuzzy_match_cutoff":  85,      # rapidfuzz score threshold (0-100)
    "date_window_days":    3,       # bank date vs GL date max delta
    "large_tx_threshold":  50_000,  # flag any single transaction above this
}

# ── Export settings ───────────────────────────────────────────────────
EXPORT = {
    "pdf_page_size": "A4",
    "excel_freeze_panes": True,
    "html_theme": "professional_dark",
    "decimal_places": 0,          # round to whole dollars in statements
    "thousands_separator": True,
}

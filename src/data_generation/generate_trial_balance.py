"""
generate_trial_balance.py
=========================
Generates a simulated ERP Trial Balance extract —
the pre-close, period-level aggregated view of all
account balances before financial statements are prepared.

Output: data/raw/trial_balance.csv

This is the "source of truth" that the ETL pipeline reads
before building the three core financial statements.

Run:
    python src/data_generation/generate_trial_balance.py
"""

import sys
from pathlib import Path

import pandas as pd
import numpy as np

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from config.chart_of_accounts import CHART_OF_ACCOUNTS
from config.pipeline_config import SIMULATION, DATA_RAW


def build_trial_balance(gl_df: pd.DataFrame) -> pd.DataFrame:
    """
    Aggregate the GL into a period-level trial balance.
    Each row = one account for one period, showing:
      - Total debits
      - Total credits
      - Net balance (debit positive, credit negative per normal balance)
    """
    # Aggregate GL by period + account_code
    agg = (
        gl_df[gl_df["_anomaly_flag"] == ""]   # exclude anomaly rows from TB
        .groupby(["period", "account_code", "account_name"], as_index=False)
        .agg(total_debit=("debit", "sum"), total_credit=("credit", "sum"))
    )

    # Join CoA metadata
    coa_df = pd.DataFrame.from_dict(CHART_OF_ACCOUNTS, orient="index").reset_index()
    coa_df.columns = ["account_code", "coa_name", "statement", "group", "subgroup", "normal", "type"]

    tb = agg.merge(coa_df[["account_code", "statement", "group", "subgroup", "normal", "type"]],
                   on="account_code", how="left")

    # Net balance: debits - credits; flip sign for credit-normal accounts
    tb["net_balance"] = (tb["total_debit"] - tb["total_credit"]).round(2)

    # For credit-normal accounts (Revenue, Liabilities, Equity),
    # a positive net_balance means the account has a credit balance —
    # we store the absolute balance and a "normal_balance_type" column
    tb["ending_balance"] = np.where(
        tb["normal"] == "credit",
        (tb["total_credit"] - tb["total_debit"]).round(2),
        (tb["total_debit"] - tb["total_credit"]).round(2),
    )

    # Check: every IS account should net to positive for revenue, expense
    tb["in_balance"] = tb["ending_balance"] >= 0

    # Add year / month columns for easy filtering
    tb["year"]  = tb["period"].str[:4].astype(int)
    tb["month"] = tb["period"].str[5:7].astype(int)

    # Sort
    tb = tb.sort_values(["period", "statement", "group", "account_code"]).reset_index(drop=True)
    tb.insert(0, "tb_row_id", range(1, len(tb) + 1))

    return tb


def generate_opening_balances() -> pd.DataFrame:
    """
    Generate realistic opening Balance Sheet balances for the
    start of the simulation period (Jan 2023). These represent
    carried-forward balances from prior years.
    """
    opening = {
        # Current Assets
        "1001": 1_250_000,  # Cash
        "1002":   850_000,  # AR
        "1003":   (25_000), # Allowance (contra – will be stored as negative)
        "1010":   430_000,  # Inventory
        "1020":    60_000,  # Prepaid
        "1030":   200_000,  # ST Investments
        # Non-Current Assets
        "1100": 3_800_000,  # PP&E
        "1101":  (920_000), # Acc. Depreciation (contra)
        "1110":   650_000,  # Intangibles
        "1111":  (180_000), # Acc. Amortisation (contra)
        "1120":   500_000,  # LT Investments
        # Current Liabilities
        "2001":  (380_000), # AP
        "2002":  (145_000), # Accrued Liabilities
        "2003":   (90_000), # Deferred Revenue
        "2010":  (200_000), # ST Debt
        "2011":  (100_000), # Current portion LT Debt
        "2020":   (55_000), # Tax payable
        # Non-Current Liabilities
        "2100": (1_500_000),# LT Debt
        "2101":   (80_000), # Deferred tax
        # Equity
        "3001":  (500_000), # Common stock
        "3002": (1_200_000),# APIC
        "3010": 2_465_000,  # Retained Earnings (balancing figure: Assets = Liab + Equity)
        "3020":    100_000, # Treasury stock (debit balance)
    }

    rows = []
    for code, balance in opening.items():
        meta = CHART_OF_ACCOUNTS.get(code, {})
        rows.append({
            "account_code":    code,
            "account_name":    meta.get("name", "Unknown"),
            "statement":       meta.get("statement", "BS"),
            "group":           meta.get("group", ""),
            "subgroup":        meta.get("subgroup", ""),
            "type":            meta.get("type", ""),
            "opening_balance": balance,
            "period":          "2022-12",  # prior year closing = current year opening
        })

    df = pd.DataFrame(rows)
    return df


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(ROOT / "src" / "data_generation"))
    from generate_gl import generate_general_ledger

    DATA_RAW.mkdir(parents=True, exist_ok=True)

    print("Generating GL...")
    gl = generate_general_ledger()

    print("\nBuilding trial balance...")
    tb = build_trial_balance(gl)
    tb_path = DATA_RAW / "trial_balance.csv"
    tb.to_csv(tb_path, index=False)
    print(f"  Rows: {len(tb):,}")
    print(f"  Saved → {tb_path}")

    print("\nBuilding opening balances...")
    ob = generate_opening_balances()
    ob_path = DATA_RAW / "opening_balances.csv"
    ob.to_csv(ob_path, index=False)
    print(f"  Saved → {ob_path}")

    # Quick sanity: BS should balance (Assets = Liabilities + Equity)
    latest = tb[tb["period"] == SIMULATION["current_period"]]
    assets = latest[latest["group"].str.contains("Asset")]["ending_balance"].sum()
    liab   = latest[latest["group"].str.contains("Liabilit")]["ending_balance"].sum()
    equity = latest[latest["group"] == "Equity"]["ending_balance"].sum()
    print(f"\nSanity (current period):")
    print(f"  Total Assets: ${assets:,.0f}")
    print(f"  Liab + Equity: ${liab + equity:,.0f}")

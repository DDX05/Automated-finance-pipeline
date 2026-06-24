"""
generate_bank_statement.py
==========================
Generates a simulated bank statement CSV that mirrors most GL cash entries
but includes deliberate mismatches (missing entries, timing differences,
bank charges not in GL) to test the reconciliation engine.

Output: data/raw/bank_statement.csv

Run:
    python src/data_generation/generate_bank_statement.py
"""

import sys
import random
import uuid
from pathlib import Path

import numpy as np
import pandas as pd
from faker import Faker

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from config.pipeline_config import SIMULATION, DATA_RAW

fake = Faker()
Faker.seed(SIMULATION["random_seed"] + 1)
np.random.seed(SIMULATION["random_seed"] + 1)
random.seed(SIMULATION["random_seed"] + 1)

BANK_ACCOUNT = "BK-0042-9981"
BANK_NAME    = "First National Commercial Bank"

TRANSACTION_TYPES = [
    "ACH Credit",
    "ACH Debit",
    "Wire Transfer",
    "Check Payment",
    "Direct Deposit",
    "Card Transaction",
    "Bank Fee",
    "Interest Credit",
    "ATM Withdrawal",
    "Online Transfer",
]

BANK_REFERENCE_PREFIXES = ["TXN", "REF", "CHK", "ACH", "WIR"]


def _bank_ref() -> str:
    prefix = random.choice(BANK_REFERENCE_PREFIXES)
    return f"{prefix}-{str(uuid.uuid4())[:10].upper()}"


def _date_with_jitter(date_str: str, jitter_days: int = 2) -> str:
    """Add ±jitter_days to simulate bank-vs-GL timing differences."""
    dt = pd.Timestamp(date_str)
    delta = random.randint(-jitter_days, jitter_days)
    new_dt = dt + pd.Timedelta(days=delta)
    # Clamp to same month
    if new_dt.month != dt.month:
        new_dt = dt
    return new_dt.strftime("%Y-%m-%d")


def generate_bank_statement(gl_df: pd.DataFrame) -> pd.DataFrame:
    """
    Build a bank statement by:
      1. Mirroring GL cash transactions (account 1001) with slight date jitter
         and occasional description mutation (to test fuzzy matching)
      2. Adding bank-only entries (fees, interest) not in the GL
      3. Omitting a controlled subset of GL entries (missing bank matches)
    """
    rows: list[dict] = []
    cfg  = SIMULATION["anomaly_config"]

    # ── Step 1: Mirror GL cash entries ───────────────────────────────
    cash_gl = gl_df[gl_df["account_code"] == "1001"].copy()
    # Exclude anomaly rows from mirroring (they shouldn't match)
    clean_cash = cash_gl[cash_gl["_anomaly_flag"] == ""].copy()

    # Choose rows to intentionally DROP (simulating missing bank entries)
    drop_idx = set(random.sample(
        list(clean_cash.index),
        min(cfg["missing_bank_matches"], len(clean_cash))
    ))

    mirrored_count = 0
    for idx, gl_row in clean_cash.iterrows():
        if idx in drop_idx:
            continue  # deliberately omit this GL entry from bank statement

        amount = gl_row["debit"] - gl_row["credit"]  # positive = inflow, negative = outflow
        bank_date = _date_with_jitter(gl_row["date"].strftime("%Y-%m-%d"))

        # Occasionally mutate description slightly (tests fuzzy match)
        desc = gl_row["description"]
        if random.random() < 0.15:
            words = desc.split()
            if words:
                words[random.randint(0, len(words)-1)] = fake.word().upper()
            desc = " ".join(words)

        rows.append({
            "bank_ref":        _bank_ref(),
            "bank_account":    BANK_ACCOUNT,
            "bank_name":       BANK_NAME,
            "transaction_date": bank_date,
            "value_date":       bank_date,
            "period":           gl_row["period"],
            "description":      desc,
            "transaction_type": random.choice(TRANSACTION_TYPES[:6]),
            "amount":           round(amount, 2),  # positive=credit/inflow, negative=debit/outflow
            "running_balance":  None,              # filled in later
            "counterparty":     fake.company(),
            "gl_journal_ref":   gl_row["journal_id"],  # hidden link (for validation only)
            "_source":          "GL_MIRROR",
        })
        mirrored_count += 1

    print(f"  Mirrored {mirrored_count:,} GL cash entries")
    print(f"  Dropped  {len(drop_idx):,} entries (missing bank matches)")

    # ── Step 2: Bank-only entries (not in GL) ─────────────────────────
    for period in SIMULATION["periods"]:
        # Monthly bank fee
        rows.append({
            "bank_ref":        _bank_ref(),
            "bank_account":    BANK_ACCOUNT,
            "bank_name":       BANK_NAME,
            "transaction_date": f"{period}-28",
            "value_date":       f"{period}-28",
            "period":           period,
            "description":      "Monthly Account Maintenance Fee",
            "transaction_type": "Bank Fee",
            "amount":           -round(random.uniform(150, 400), 2),
            "running_balance":  None,
            "counterparty":     BANK_NAME,
            "gl_journal_ref":   "",
            "_source":          "BANK_ONLY",
        })

        # Quarterly interest credit
        month = int(period[5:7])
        if month % 3 == 0:
            rows.append({
                "bank_ref":        _bank_ref(),
                "bank_account":    BANK_ACCOUNT,
                "bank_name":       BANK_NAME,
                "transaction_date": f"{period}-30" if month in [6, 9] else f"{period}-31",
                "value_date":       f"{period}-30" if month in [6, 9] else f"{period}-31",
                "period":           period,
                "description":      "Quarterly Interest Credit",
                "transaction_type": "Interest Credit",
                "amount":           round(random.uniform(800, 3_500), 2),
                "running_balance":  None,
                "counterparty":     BANK_NAME,
                "gl_journal_ref":   "",
                "_source":          "BANK_ONLY",
            })

        # Occasional NSF / returned payment
        if random.random() < 0.08:
            rows.append({
                "bank_ref":        _bank_ref(),
                "bank_account":    BANK_ACCOUNT,
                "bank_name":       BANK_NAME,
                "transaction_date": f"{period}-{random.randint(10,25):02d}",
                "value_date":       f"{period}-{random.randint(10,25):02d}",
                "period":           period,
                "description":      "NSF Returned Item",
                "transaction_type": "Bank Fee",
                "amount":           -round(random.uniform(500, 2_500), 2),
                "running_balance":  None,
                "counterparty":     fake.company(),
                "gl_journal_ref":   "",
                "_source":          "BANK_ONLY_NSF",
            })

    # ── Step 3: Sort and compute running balance ───────────────────────
    df = pd.DataFrame(rows)
    df["transaction_date"] = pd.to_datetime(df["transaction_date"], errors="coerce")
    df = df.sort_values("transaction_date").reset_index(drop=True)
    df.insert(0, "bank_row_id", range(1, len(df) + 1))

    # Opening balance
    opening_balance = 1_250_000.00
    df["running_balance"] = opening_balance + df["amount"].cumsum()
    df["running_balance"] = df["running_balance"].round(2)

    print(f"  Bank statement rows: {len(df):,}")
    print(f"  Bank-only entries:   {(df['_source'] != 'GL_MIRROR').sum():,}")
    print(f"  Closing balance:     ${df['running_balance'].iloc[-1]:,.2f}")
    return df


if __name__ == "__main__":
    from generate_gl import generate_general_ledger

    DATA_RAW.mkdir(parents=True, exist_ok=True)

    print("Loading GL data...")
    gl = generate_general_ledger()
    gl_path = DATA_RAW / "general_ledger.csv"
    gl.to_csv(gl_path, index=False)
    print(f"  Saved GL → {gl_path}")

    print("\nGenerating bank statement...")
    bank = generate_bank_statement(gl)
    bank_path = DATA_RAW / "bank_statement.csv"
    bank.to_csv(bank_path, index=False)
    print(f"  Saved bank → {bank_path}\n")
    print(bank.tail(5).to_string())

"""
generate_gl.py
==============
Generates a realistic simulated General Ledger (GL) extract
mimicking an ERP export (e.g., SAP, Oracle NetSuite, Sage).

Output: data/raw/general_ledger.csv

Each row is one side of a double-entry journal entry.
Every journal_id must have debits == credits (balanced entry).
Anomalies are deliberately injected per pipeline_config.py.

Run:
    python src/data_generation/generate_gl.py
"""

import sys
import random
import uuid
from pathlib import Path

import numpy as np
import pandas as pd
from faker import Faker

# ── path bootstrap ────────────────────────────────────────────────────
ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from config.chart_of_accounts import CHART_OF_ACCOUNTS
from config.pipeline_config import SIMULATION, GROWTH, DATA_RAW

fake = Faker()
Faker.seed(SIMULATION["random_seed"])
np.random.seed(SIMULATION["random_seed"])
random.seed(SIMULATION["random_seed"])

# ── Account code buckets ──────────────────────────────────────────────
# REVENUE_ACCTS feeds build_revenue_entry(), which represents core
# operating revenue recognition each period. It must be restricted to
# 4xxx accounts only — CHART_OF_ACCOUNTS also types Interest Income
# (7001) as "Revenue"/credit-normal (correct for P&L sign purposes),
# but it is a NON-OPERATING line and must never be randomly selected
# as a stand-in for "this month's service/product revenue".
REVENUE_ACCTS  = [k for k, v in CHART_OF_ACCOUNTS.items()
                   if v["type"] == "Revenue" and v["normal"] == "credit" and k.startswith("4")]
# Core operating lines that should absorb the bulk of each period's
# revenue. Other Income (4020) is excluded — it's an INCIDENTAL line
# (one-off gains, minor fee income) and must never be treated as a
# core stream to split a whole month's revenue across; see
# build_revenue_entry(), which caps it at a small separate percentage.
CORE_REVENUE_ACCTS = [a for a in REVENUE_ACCTS if a != "4020"]
OTHER_INCOME_ACCT  = "4020"
COGS_ACCTS     = [k for k, v in CHART_OF_ACCOUNTS.items() if v["group"] == "COGS"]
OPEX_ACCTS     = [k for k, v in CHART_OF_ACCOUNTS.items() if v["group"] == "Operating Expenses"]
ASSET_ACCTS    = [k for k, v in CHART_OF_ACCOUNTS.items() if v["type"] == "Asset"     and v["normal"] == "debit"]
# Subset used for volume-padding "misc" entries — excludes Cash (1001) and
# AR (1002), which are tightly tracked by the AR/AP working-capital cycle
# in generate_general_ledger() and must not be perturbed by unrelated noise.
MISC_ASSET_ACCTS = [a for a in ASSET_ACCTS if a not in ("1001", "1002")]
LIAB_ACCTS     = [k for k, v in CHART_OF_ACCOUNTS.items() if v["type"] == "Liability"]
EQUITY_ACCTS   = [k for k, v in CHART_OF_ACCOUNTS.items() if v["type"] == "Equity"]
INTEREST_ACCTS = ["7001", "7002"]
TAX_ACCTS      = ["7010"]

# ── Recurring journal templates ───────────────────────────────────────
JOURNAL_TEMPLATES = [
    "Revenue Recognition",
    "Cash Receipt",
    "Vendor Payment",
    "Payroll Journal",
    "Depreciation Run",
    "Accrual Entry",
    "Prepaid Amortisation",
    "Inventory Adjustment",
    "Interest Accrual",
    "Tax Provision",
    "Intercompany Elimination",
    "Bank Transfer",
]

DEPARTMENTS = ["Sales", "Operations", "Finance", "HR", "IT", "Marketing", "Legal", "R&D"]
COST_CENTRES = ["CC-100", "CC-200", "CC-300", "CC-400", "CC-500"]


def _period_revenue(period: str) -> float:
    """Compute seasonality-adjusted monthly revenue for a given YYYY-MM period."""
    year, month = int(period[:4]), int(period[5:7])
    base = GROWTH["base_monthly_revenue"]
    yoy  = GROWTH["yoy_growth_rate"]
    sea  = GROWTH["seasonality"][month]
    noise = 1 + np.random.normal(0, GROWTH["noise_std"])

    # 2024 gets the YoY uplift vs 2023
    year_factor = (1 + yoy) if year >= 2024 else 1.0
    return base * year_factor * sea * noise


def _make_journal_id() -> str:
    return "JE-" + str(uuid.uuid4())[:8].upper()


def _random_date_in_period(period: str) -> str:
    """Return a random business date within the period (YYYY-MM)."""
    year, month = int(period[:4]), int(period[5:7])
    # Last day of month
    last_day = pd.Period(period, "M").days_in_month
    day = random.randint(1, last_day)
    return f"{year:04d}-{month:02d}-{day:02d}"


def build_revenue_entry(period: str, rev_amount: float) -> list[dict]:
    """
    DR Accounts Receivable / CR Revenue accounts.

    rev_amount is split: ~95-98% across 2-3 CORE_REVENUE_ACCTS (Product/
    Service/Subscription) via Dirichlet, plus a small separately-capped
    slice to Other Income (4020) representing incidental items. Other
    Income must NEVER be drawn into the same Dirichlet pool as the core
    accounts — doing so risks it randomly absorbing the majority of a
    month's revenue, which misrepresents an incidental line as a
    primary revenue stream.
    """
    rows = []
    journal_id = _make_journal_id()
    date = _random_date_in_period(period)

    other_income_pct = random.uniform(0.02, 0.05)
    other_income_amt = round(rev_amount * other_income_pct, 2)
    core_amount = round(rev_amount - other_income_amt, 2)

    accts = random.sample(CORE_REVENUE_ACCTS, k=random.randint(2, min(3, len(CORE_REVENUE_ACCTS))))
    splits = np.random.dirichlet(np.ones(len(accts))) * core_amount
    splits = [round(s, 2) for s in splits]
    splits[-1] = round(core_amount - sum(splits[:-1]), 2)  # ensure exact sum

    for acct, amt in zip(accts, splits):
        rows.append({
            "journal_id":   journal_id,
            "line_num":     len(rows) + 1,
            "date":         date,
            "period":       period,
            "account_code": acct,
            "account_name": CHART_OF_ACCOUNTS[acct]["name"],
            "debit":        0.00,
            "credit":       amt,
            "department":   random.choice(DEPARTMENTS),
            "cost_centre":  random.choice(COST_CENTRES),
            "description":  "Revenue Recognition – " + fake.bs().title(),
            "journal_type": "Revenue Recognition",
            "posted_by":    fake.name(),
            "approved_by":  fake.name(),
        })

    # Small incidental Other Income slice — capped, never part of the
    # core Dirichlet split above
    rows.append({
        "journal_id":   journal_id,
        "line_num":     len(rows) + 1,
        "date":         date,
        "period":       period,
        "account_code": OTHER_INCOME_ACCT,
        "account_name": CHART_OF_ACCOUNTS[OTHER_INCOME_ACCT]["name"],
        "debit":        0.00,
        "credit":       other_income_amt,
        "department":   random.choice(DEPARTMENTS),
        "cost_centre":  random.choice(COST_CENTRES),
        "description":  "Other Income – incidental items",
        "journal_type": "Revenue Recognition",
        "posted_by":    rows[0]["posted_by"],
        "approved_by":  rows[0]["approved_by"],
    })

    # Balancing debit to AR
    rows.append({
        "journal_id":   journal_id,
        "line_num":     len(rows) + 1,
        "date":         date,
        "period":       period,
        "account_code": "1002",
        "account_name": CHART_OF_ACCOUNTS["1002"]["name"],
        "debit":        rev_amount,
        "credit":       0.00,
        "department":   random.choice(DEPARTMENTS),
        "cost_centre":  random.choice(COST_CENTRES),
        "description":  "AR – Revenue Recognition",
        "journal_type": "Revenue Recognition",
        "posted_by":    rows[0]["posted_by"],
        "approved_by":  rows[0]["approved_by"],
    })
    return rows


def build_expense_entry(period: str, accts: list, total: float, jtype: str,
                          min_splits: int = 1, credit_account: str | None = None) -> list[dict]:
    """
    Generic expense journal: DR Expense / CR Accounts Payable or Cash.

    min_splits sets the floor on how many distinct accounts the total
    is divided across. Small ad-hoc entries (misc padding) use the
    default of 1 — a single small odds-and-ends cost is realistic.
    Whole-CATEGORY totals (e.g. "this month's entire OpEx spend") must
    pass a higher min_splits (4+) so the total can't land entirely on
    one random line item, which would misrepresent the cost structure
    (no real company posts an entire month's OpEx to one GL line).

    credit_account pins the offsetting credit to a specific account
    code instead of randomly choosing AP (2001) or Cash (1001). This
    MUST be set to "1001" for any caller outside the tracked AR/AP
    working-capital cycle in generate_general_ledger() — random AP
    credits from untracked callers (e.g. misc volume-padding entries)
    silently inflate the AP balance beyond what the cycle's own
    collection/payment logic accounts for, eventually driving AP
    negative. Defaults to the historical random choice for backward
    compatibility with callers that are themselves tracked.
    """
    rows = []
    journal_id = _make_journal_id()
    date = _random_date_in_period(period)
    n = random.randint(min(min_splits, len(accts)), min(max(min_splits, 3), len(accts)))
    chosen = random.sample(accts, n)
    splits = np.random.dirichlet(np.ones(n)) * total
    splits = [round(s, 2) for s in splits]
    splits[-1] = round(total - sum(splits[:-1]), 2)

    for acct, amt in zip(chosen, splits):
        rows.append({
            "journal_id":   journal_id,
            "line_num":     len(rows) + 1,
            "date":         date,
            "period":       period,
            "account_code": acct,
            "account_name": CHART_OF_ACCOUNTS[acct]["name"],
            "debit":        amt,
            "credit":       0.00,
            "department":   random.choice(DEPARTMENTS),
            "cost_centre":  random.choice(COST_CENTRES),
            "description":  fake.catch_phrase(),
            "journal_type": jtype,
            "posted_by":    fake.name(),
            "approved_by":  fake.name(),
        })

    # Credit side: pinned account if given, else the historical random AP/Cash choice
    cr_acct = credit_account if credit_account is not None else random.choice(["2001", "1001"])
    rows.append({
        "journal_id":   journal_id,
        "line_num":     len(rows) + 1,
        "date":         date,
        "period":       period,
        "account_code": cr_acct,
        "account_name": CHART_OF_ACCOUNTS[cr_acct]["name"],
        "debit":        0.00,
        "credit":       total,
        "department":   rows[0]["department"],
        "cost_centre":  rows[0]["cost_centre"],
        "description":  f"Offset – {jtype}",
        "journal_type": jtype,
        "posted_by":    rows[0]["posted_by"],
        "approved_by":  rows[0]["approved_by"],
    })
    return rows


def build_depreciation_entry(period: str, amount: float) -> list[dict]:
    """DR Depreciation Expense / CR Accumulated Depreciation."""
    journal_id = _make_journal_id()
    date = _random_date_in_period(period)
    name = fake.name()
    base = {
        "journal_id": journal_id, "date": date, "period": period,
        "department": "Finance", "cost_centre": "CC-100",
        "description": "Monthly depreciation run",
        "journal_type": "Depreciation Run",
        "posted_by": name, "approved_by": name,
    }
    return [
        {**base, "line_num": 1, "account_code": "6030",
         "account_name": CHART_OF_ACCOUNTS["6030"]["name"], "debit": amount, "credit": 0.0},
        {**base, "line_num": 2, "account_code": "1101",
         "account_name": CHART_OF_ACCOUNTS["1101"]["name"], "debit": 0.0, "credit": amount},
    ]


def build_payroll_entry(period: str, amount: float) -> list[dict]:
    """DR Salaries / CR Cash (simplified payroll)."""
    journal_id = _make_journal_id()
    date = _random_date_in_period(period)
    name = fake.name()
    base = {
        "journal_id": journal_id, "date": date, "period": period,
        "department": "HR", "cost_centre": "CC-300",
        "description": f"Payroll – {period}",
        "journal_type": "Payroll Journal",
        "posted_by": name, "approved_by": name,
    }
    benefits = round(amount * 0.15, 2)
    salary   = round(amount - benefits, 2)
    return [
        {**base, "line_num": 1, "account_code": "6001",
         "account_name": CHART_OF_ACCOUNTS["6001"]["name"], "debit": salary,   "credit": 0.0},
        {**base, "line_num": 2, "account_code": "6002",
         "account_name": CHART_OF_ACCOUNTS["6002"]["name"], "debit": benefits, "credit": 0.0},
        {**base, "line_num": 3, "account_code": "1001",
         "account_name": CHART_OF_ACCOUNTS["1001"]["name"], "debit": 0.0,      "credit": amount},
    ]


def build_ar_collection_entry(period: str, collection_amount: float) -> list[dict]:
    """
    DR Cash / CR Accounts Receivable — simulates customers paying down
    their balances. Without this, AR (a debit-normal account credited
    only at write-off) would grow unbounded since build_revenue_entry()
    only ever DEBITS AR.
    """
    journal_id = _make_journal_id()
    date = _random_date_in_period(period)
    name = fake.name()
    base = {
        "journal_id": journal_id, "date": date, "period": period,
        "department": "Finance", "cost_centre": "CC-100",
        "description": "AR Collections – customer remittances",
        "journal_type": "Cash Receipt",
        "posted_by": name, "approved_by": name,
    }
    return [
        {**base, "line_num": 1, "account_code": "1001",
         "account_name": CHART_OF_ACCOUNTS["1001"]["name"], "debit": collection_amount, "credit": 0.0},
        {**base, "line_num": 2, "account_code": "1002",
         "account_name": CHART_OF_ACCOUNTS["1002"]["name"], "debit": 0.0, "credit": collection_amount},
    ]


def build_ap_payment_entry(period: str, payment_amount: float) -> list[dict]:
    """
    DR Accounts Payable / CR Cash — simulates paying down vendor
    balances. Without this, AP (a credit-normal account debited only at
    write-off) would grow unbounded since build_expense_entry() credits
    AP or Cash for every cost — and most of those entries target AP.
    """
    journal_id = _make_journal_id()
    date = _random_date_in_period(period)
    name = fake.name()
    base = {
        "journal_id": journal_id, "date": date, "period": period,
        "department": "Finance", "cost_centre": "CC-100",
        "description": "AP Disbursements – vendor payments",
        "journal_type": "Vendor Payment",
        "posted_by": name, "approved_by": name,
    }
    return [
        {**base, "line_num": 1, "account_code": "2001",
         "account_name": CHART_OF_ACCOUNTS["2001"]["name"], "debit": payment_amount, "credit": 0.0},
        {**base, "line_num": 2, "account_code": "1001",
         "account_name": CHART_OF_ACCOUNTS["1001"]["name"], "debit": 0.0, "credit": payment_amount},
    ]


def build_income_entry(period: str, account_code: str, amount: float, jtype: str) -> list[dict]:
    """
    CR Income account / DR Cash — for small non-operating income lines
    like Interest Income, posted directly to cash (no AR/AP cycle).
    Mirrors build_expense_entry's shape but on the credit side.
    """
    journal_id = _make_journal_id()
    date = _random_date_in_period(period)
    name = fake.name()
    base = {
        "journal_id": journal_id, "date": date, "period": period,
        "department": "Finance", "cost_centre": "CC-100",
        "journal_type": jtype, "posted_by": name, "approved_by": name,
    }
    return [
        {**base, "line_num": 1, "account_code": "1001",
         "account_name": CHART_OF_ACCOUNTS["1001"]["name"],
         "debit": amount, "credit": 0.0,
         "description": f"Cash receipt – {jtype}"},
        {**base, "line_num": 2, "account_code": account_code,
         "account_name": CHART_OF_ACCOUNTS[account_code]["name"],
         "debit": 0.0, "credit": amount,
         "description": f"{CHART_OF_ACCOUNTS[account_code]['name']} – monthly"},
    ]


# ── Anomaly injectors ─────────────────────────────────────────────────

def inject_unbalanced_entry(period: str) -> list[dict]:
    """Create a journal entry where debits ≠ credits (integrity failure)."""
    journal_id = _make_journal_id()
    date = _random_date_in_period(period)
    amount = round(random.uniform(1_000, 20_000), 2)
    name = fake.name()
    # Intentionally missing the credit line
    return [{
        "journal_id":   journal_id, "line_num": 1,
        "date":         date,       "period":   period,
        "account_code": "6040",
        "account_name": CHART_OF_ACCOUNTS["6040"]["name"],
        "debit":        amount,     "credit":   0.0,
        "department":   "Finance",  "cost_centre": "CC-100",
        "description":  "ANOMALY: Unbalanced entry – missing credit side",
        "journal_type": "Manual Adjustment",
        "posted_by":    name,       "approved_by": "",  # no approver!
        "_anomaly_flag": "UNBALANCED",
    }]


def inject_duplicate(existing_row: dict) -> dict:
    """Return a near-identical copy of an existing row (duplicate transaction)."""
    dup = existing_row.copy()
    dup["journal_id"]    = _make_journal_id()
    dup["description"]   = existing_row["description"] + " [DUPLICATE]"
    dup["_anomaly_flag"] = "DUPLICATE"
    return dup


def inject_invalid_account(period: str) -> list[dict]:
    """Row referencing a non-existent account code."""
    journal_id = _make_journal_id()
    date = _random_date_in_period(period)
    amount = round(random.uniform(500, 5_000), 2)
    name = fake.name()
    return [
        {
            "journal_id": journal_id, "line_num": 1,
            "date": date, "period": period,
            "account_code": "9999",          # <-- does not exist in CoA
            "account_name": "UNKNOWN ACCOUNT",
            "debit": amount, "credit": 0.0,
            "department": "IT", "cost_centre": "CC-500",
            "description": "ANOMALY: Invalid account code",
            "journal_type": "Manual Adjustment",
            "posted_by": name, "approved_by": name,
            "_anomaly_flag": "INVALID_ACCOUNT",
        },
        {
            "journal_id": journal_id, "line_num": 2,
            "date": date, "period": period,
            "account_code": "1001",
            "account_name": CHART_OF_ACCOUNTS["1001"]["name"],
            "debit": 0.0, "credit": amount,
            "department": "IT", "cost_centre": "CC-500",
            "description": "Offset – invalid account entry",
            "journal_type": "Manual Adjustment",
            "posted_by": name, "approved_by": name,
            "_anomaly_flag": "INVALID_ACCOUNT",
        },
    ]


def inject_large_round_amount(period: str) -> list[dict]:
    """Suspiciously large, round-number transaction — fraud indicator."""
    journal_id = _make_journal_id()
    date = _random_date_in_period(period)
    amount = random.choice([100_000, 250_000, 500_000, 1_000_000])
    name = fake.name()
    return [
        {
            "journal_id": journal_id, "line_num": 1,
            "date": date, "period": period,
            "account_code": "6040",
            "account_name": CHART_OF_ACCOUNTS["6040"]["name"],
            "debit": amount, "credit": 0.0,
            "department": random.choice(DEPARTMENTS),
            "cost_centre": random.choice(COST_CENTRES),
            "description": "ANOMALY: Large round-number vendor payment",
            "journal_type": "Vendor Payment",
            "posted_by": name, "approved_by": name,
            "_anomaly_flag": "LARGE_ROUND",
        },
        {
            "journal_id": journal_id, "line_num": 2,
            "date": date, "period": period,
            "account_code": "2001",
            "account_name": CHART_OF_ACCOUNTS["2001"]["name"],
            "debit": 0.0, "credit": amount,
            "department": random.choice(DEPARTMENTS),
            "cost_centre": random.choice(COST_CENTRES),
            "description": "Offset – large payment",
            "journal_type": "Vendor Payment",
            "posted_by": name, "approved_by": name,
            "_anomaly_flag": "LARGE_ROUND",
        },
    ]


# ── Main generator ────────────────────────────────────────────────────

def generate_general_ledger() -> pd.DataFrame:
    """
    Generate 24 months of GL data with realistic accounting entries
    and deliberately injected anomalies.
    """
    all_rows: list[dict] = []
    periods = SIMULATION["periods"]
    anomalies = SIMULATION["anomaly_config"]
    inject = SIMULATION["inject_anomalies"]

    # Distribute anomaly injections across periods
    unbalanced_periods = random.choices(periods[-6:], k=anomalies["unbalanced_entries"])
    invalid_periods    = random.choices(periods,      k=anomalies["invalid_account_codes"])
    large_periods      = random.choices(periods[-6:], k=anomalies["large_round_amounts"])

    print(f"Generating GL for {len(periods)} periods...")

    # Running AR/AP balances — start from opening_balances.csv values
    # (AR opening = $850,000, AP opening = $380,000). Each period:
    #   1. A collection entry CREDITS AR for ~COLLECTION_RATE of the
    #      balance that existed BEFORE this period's new revenue is
    #      added — i.e. collecting on LAST period's sales. Doing the
    #      collection first (against the pre-revenue balance) rather
    #      than after adding this period's revenue is what produces a
    #      realistic ~30-day DSO: at any point in time, AR consists
    #      almost entirely of the most recent month's uncollected
    #      sales, since that month's collection hasn't happened yet.
    #   2. Revenue entry DEBITS AR by that period's revenue
    #   3. Expense entries CREDIT AP for COGS/OpEx
    #   4. A payment entry DEBITS AP for ~PAYMENT_RATE of the balance
    #      that existed before this period's new costs, by the same
    #      pre-addition logic — producing a realistic ~30-day DPO.
    # This keeps AR/AP oscillating around a steady-state of roughly
    # one month's revenue/costs rather than collapsing toward zero.
    running_ar = 850_000.0
    running_ap = 380_000.0
    AR_COLLECTION_RATE = 0.95   # ~95% of LAST period's AR collected this period
    AP_PAYMENT_RATE    = 0.92   # ~92% of LAST period's AP paid this period

    # Track rolling pretax income for quarterly tax provisioning —
    # tax should be ~21% of the QUARTER's pretax income, not 21% of a
    # single month's revenue (which double-counts across the 3 months
    # and ignores expenses entirely).
    quarter_pretax_accumulator = 0.0

    for period in periods:
        rev = round(_period_revenue(period), 2)

        # Realistic cost structure: COGS + OpEx + Payroll ≈ 74-82% of
        # revenue, leaving an 18-26% pretax operating margin before
        # depreciation/interest/tax — typical for a mid-size services/
        # product company. (Calibrated empirically against the actual
        # misc-padding noise this generator also posts to these same
        # account pools — see MISC_ASSET_ACCTS / build_expense_entry
        # callers below — so the realised full-dataset margin lands
        # solidly positive rather than just on the cusp of breakeven.)
        cogs_pct    = random.uniform(0.34, 0.39)
        opex_pct    = random.uniform(0.18, 0.23)
        payroll_pct = random.uniform(0.16, 0.20)
        depr_amount = round(random.uniform(40_000, 60_000), 2)

        cogs_amt    = round(rev * cogs_pct, 2)
        opex_amt    = round(rev * opex_pct, 2)
        payroll_amt = round(rev * payroll_pct, 2)

        # ── 1. AR collections — against LAST period's balance, BEFORE
        #      this period's new revenue is added (produces ~30-day DSO)
        collection_amt = round(running_ar * AR_COLLECTION_RATE, 2)
        collection_amt = min(collection_amt, running_ar)  # never overcollect
        if collection_amt > 0:
            all_rows += build_ar_collection_entry(period, collection_amt)
            running_ar -= collection_amt

        # ── 2. Revenue (debits AR) ───────────────────────────────────
        all_rows += build_revenue_entry(period, rev)
        running_ar += rev

        # ── 3. AP payments — against LAST period's balance, BEFORE
        #      this period's new costs are added (produces ~30-day DPO)
        payment_amt = round(running_ap * AP_PAYMENT_RATE, 2)
        payment_amt = min(payment_amt, running_ap)
        if payment_amt > 0:
            all_rows += build_ap_payment_entry(period, payment_amt)
            running_ap -= payment_amt

        # ── 4. Cost entries (credit AP) ───────────────────────────────
        # credit_account="2001" pins 100% of these to Accounts Payable —
        # this MUST match what running_ap below assumes (cogs_amt +
        # opex_amt added in full), or the tracked balance and the actual
        # ledger AP balance diverge and the payment-rate calculation
        # above will systematically overpay against the real balance,
        # eventually driving AP negative.
        all_rows += build_expense_entry(period, COGS_ACCTS, cogs_amt, "Cost of Sales", min_splits=3, credit_account="2001")
        all_rows += build_expense_entry(period, OPEX_ACCTS, opex_amt, "Operating Expense", min_splits=6, credit_account="2001")
        all_rows += build_payroll_entry(period, payroll_amt)   # payroll settles via Cash directly
        running_ap += cogs_amt + opex_amt   # only AP-routed costs add to AP balance

        all_rows += build_depreciation_entry(period, depr_amount)

        # ── 5. Interest (monthly accrual, smaller scale) ──────────────
        int_amt = round(random.uniform(8_000, 15_000), 2)
        all_rows += build_expense_entry(period, ["7002"], int_amt, "Interest Accrual", credit_account="1001")

        int_income_amt = round(random.uniform(1_500, 4_000), 2)   # modest yield on idle cash
        all_rows += build_income_entry(period, "7001", int_income_amt, "Interest Accrual")

        # ── 6. Quarterly tax provision on cumulative pretax income ────
        pretax_this_month = rev - cogs_amt - opex_amt - payroll_amt - depr_amount - int_amt + int_income_amt
        quarter_pretax_accumulator += pretax_this_month

        month = int(period[5:7])
        if month % 3 == 0:
            # Provision 21% of the quarter's pretax income (floor at 0 —
            # no tax benefit recognised on a loss quarter in this sim).
            # Paid directly from Cash — tax liabilities don't run
            # through the trade-payables (AP) cycle.
            tax_amt = round(max(quarter_pretax_accumulator, 0) * 0.21, 2)
            if tax_amt > 0:
                all_rows += build_expense_entry(period, ["7010"], tax_amt, "Tax Provision", credit_account="1001")
            quarter_pretax_accumulator = 0.0  # reset for next quarter

        # Additional miscellaneous entries to hit target volume
        misc_count = max(0, SIMULATION["gl_transactions_per_period"] - len([r for r in all_rows if r["period"] == period]))
        for _ in range(misc_count // 4):
            acct_pool = random.choice([COGS_ACCTS, OPEX_ACCTS, MISC_ASSET_ACCTS])
            amt = round(random.uniform(500, 15_000), 2)
            all_rows += build_expense_entry(period, acct_pool, amt, random.choice(JOURNAL_TEMPLATES),
                                              credit_account="1001")

    # ── Inject anomalies ──────────────────────────────────────────────
    if inject:
        print("  Injecting anomalies...")

        for p in unbalanced_periods:
            all_rows += inject_unbalanced_entry(p)

        for p in invalid_periods:
            all_rows += inject_invalid_account(p)

        for p in large_periods:
            all_rows += inject_large_round_amount(p)

        # Duplicates: pick random existing rows and clone them
        sample_rows = [r for r in all_rows if "_anomaly_flag" not in r]
        dups = random.sample(sample_rows, min(anomalies["duplicate_transactions"], len(sample_rows)))
        for row in dups:
            all_rows.append(inject_duplicate(row))

    df = pd.DataFrame(all_rows)

    # Clean up types
    df["debit"]  = pd.to_numeric(df["debit"],  errors="coerce").fillna(0).round(2)
    df["credit"] = pd.to_numeric(df["credit"], errors="coerce").fillna(0).round(2)
    df["date"]   = pd.to_datetime(df["date"])
    df["_anomaly_flag"] = df.get("_anomaly_flag", pd.Series("", index=df.index)).fillna("")

    # Sort by date then journal_id
    df = df.sort_values(["date", "journal_id", "line_num"]).reset_index(drop=True)
    df.insert(0, "gl_row_id", range(1, len(df) + 1))

    print(f"  GL rows generated: {len(df):,}")
    print(f"  Anomaly rows:      {(df['_anomaly_flag'] != '').sum():,}")
    return df


if __name__ == "__main__":
    DATA_RAW.mkdir(parents=True, exist_ok=True)
    gl = generate_general_ledger()
    out = DATA_RAW / "general_ledger.csv"
    gl.to_csv(out, index=False)
    print(f"\n✓ Saved → {out}")
    print(gl.head(10).to_string())

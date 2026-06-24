"""
statement_builder.py
=====================
Phase 4 — Core computation layer shared by all three financial statements.

Two fundamentally different aggregation modes exist in this pipeline:

  PERIOD values  (Income Statement)
    The trial_balance table's `ending_balance` for a given period IS
    the period's flow — e.g. "Revenue recognised in 2024-12". No
    carry-forward needed; each period is independent.

  CUMULATIVE values (Balance Sheet)
    A Balance Sheet account's reported balance is a STOCK, not a flow —
    e.g. "Cash on hand AT THE END of 2024-12" = opening balance (as of
    2022-12-31) + every period's activity from 2023-01 through 2024-12,
    inclusive. This module computes that running total per account.

  RETAINED EARNINGS is a special case of cumulative BS: it has zero GL
  activity of its own (see opening_balances.csv) but rolls forward each
  period by that period's Net Income less Dividends Declared (account
  3011, also zero GL activity in this simulation → dividends = 0
  throughout, so RE simply accumulates Net Income).

All functions here are pure: (trial_balance_df, opening_balances_df,
period) in → DataFrame/dict out. Statement-specific formatting and
layout live in income_statement.py / balance_sheet.py / cash_flow.py.
"""

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from config.chart_of_accounts import CHART_OF_ACCOUNTS
from config.pipeline_config import SIMULATION

RETAINED_EARNINGS_CODE = "3010"
DIVIDENDS_CODE         = "3011"


# ── Period (flow) values — Income Statement ─────────────────────────

def get_period_balances(tb: pd.DataFrame, period: str) -> pd.DataFrame:
    """
    Return the trial balance rows for exactly one period, with
    `ending_balance` representing that period's flow for each account.
    Used directly by the Income Statement (IS accounts have no
    meaningful "cumulative" balance — P&L resets each period).
    """
    return tb[tb["period"] == period].copy()


def get_net_income(tb: pd.DataFrame, period: str) -> float:
    """
    Net Income for a single period = sum of all IS-statement
    ending_balances, where Revenue/Other Income are positive (credit
    normal → ending_balance already positive-of-credit) and all
    Expense/COGS/Tax groups are subtracted (debit normal →
    ending_balance already positive-of-debit, so we subtract it).
    """
    period_tb = get_period_balances(tb, period)
    is_rows = period_tb[period_tb["statement"] == "IS"]

    revenue_like = is_rows[is_rows["normal"] == "credit"]["ending_balance"].sum()
    expense_like = is_rows[is_rows["normal"] == "debit"]["ending_balance"].sum()

    return round(revenue_like - expense_like, 2)


# ── Cumulative (stock) values — Balance Sheet ────────────────────────

def get_cumulative_bs_balances(tb: pd.DataFrame, ob: pd.DataFrame, period: str) -> pd.DataFrame:
    """
    For every Balance Sheet account, compute the CUMULATIVE balance as
    of the end of `period`:

        cumulative_balance = opening_balance
                            + sum(ending_balance for all periods
                                  from 2023-01 through `period`,
                                  inclusive)

    Both `opening_balance` and `ending_balance` use the SAME sign
    convention (positive = balance in the account's own normal-balance
    direction; see generate_trial_balance.py), so they sum directly.

    Retained Earnings (3010) is handled separately by
    roll_forward_retained_earnings() and is OVERWRITTEN in the
    returned frame — its raw cumulative GL activity is zero (the
    account has no postings), so the naive formula above would just
    return its opening balance for every period, which is wrong.

    Returns one row per BS account with columns:
        account_code, account_name, statement, group, subgroup,
        type, normal, opening_balance, period_activity_cumulative,
        cumulative_balance
    """
    periods_to_date = [p for p in SIMULATION["periods"] if p <= period]

    bs_tb = tb[(tb["statement"] == "BS") & (tb["period"].isin(periods_to_date))]
    activity = (
        bs_tb.groupby(["account_code", "account_name", "group", "subgroup", "type", "normal"], as_index=False)
             ["ending_balance"].sum()
             .rename(columns={"ending_balance": "period_activity_cumulative"})
    )

    ob_bs = ob[ob["statement"] == "BS"][["account_code", "opening_balance"]]

    merged = ob_bs.merge(activity, on="account_code", how="left")
    merged["period_activity_cumulative"] = merged["period_activity_cumulative"].fillna(0.0)

    # Fill metadata for accounts with NO GL activity at all (e.g. Equity)
    # by pulling from the Chart of Accounts directly
    for col, key in [("account_name", "name"), ("group", "group"),
                      ("subgroup", "subgroup"), ("type", "type"), ("normal", "normal")]:
        missing = merged[col].isna()
        if missing.any():
            merged.loc[missing, col] = merged.loc[missing, "account_code"].map(
                lambda c: CHART_OF_ACCOUNTS.get(str(c), {}).get(key)
            )

    merged["cumulative_balance"] = (merged["opening_balance"] + merged["period_activity_cumulative"]).round(2)

    return merged.sort_values(["group", "subgroup", "account_code"]).reset_index(drop=True)


def roll_forward_retained_earnings(tb: pd.DataFrame, ob: pd.DataFrame, period: str) -> float:
    """
    Retained Earnings at end of `period` = opening RE (2022-12)
    + sum of Net Income for every period from 2023-01 through `period`
    - sum of Dividends Declared for the same range (always $0 here,
      since account 3011 has no GL postings — included for
      completeness / future extensibility).
    """
    periods_to_date = [p for p in SIMULATION["periods"] if p <= period]

    opening_re = float(ob.loc[ob["account_code"] == RETAINED_EARNINGS_CODE, "opening_balance"].iloc[0])

    cumulative_net_income = sum(get_net_income(tb, p) for p in periods_to_date)

    # Dividends: account 3011 is debit-normal (reduces equity). Sum its
    # period activity the same way BS cumulative does — will be 0.0 in
    # this dataset, but written generally.
    div_tb = tb[(tb["account_code"] == DIVIDENDS_CODE) & (tb["period"].isin(periods_to_date))]
    cumulative_dividends = div_tb["ending_balance"].sum() if not div_tb.empty else 0.0

    return round(opening_re + cumulative_net_income - cumulative_dividends, 2)


def get_balance_sheet_snapshot(tb: pd.DataFrame, ob: pd.DataFrame, period: str) -> pd.DataFrame:
    """
    Full BS snapshot for `period`: cumulative balances for every BS
    account, with Retained Earnings overridden by its proper
    roll-forward (Net Income accumulation) rather than the naive
    opening+activity formula (which would be flat, since 3010 has zero
    GL postings).
    """
    snapshot = get_cumulative_bs_balances(tb, ob, period)

    re_balance = roll_forward_retained_earnings(tb, ob, period)
    re_mask = snapshot["account_code"] == RETAINED_EARNINGS_CODE
    snapshot.loc[re_mask, "cumulative_balance"] = re_balance
    snapshot.loc[re_mask, "period_activity_cumulative"] = re_balance - snapshot.loc[re_mask, "opening_balance"].iloc[0]

    return snapshot


# ── Accounting equation check ────────────────────────────────────────

def check_accounting_equation(snapshot: pd.DataFrame) -> dict:
    """
    Assets = Liabilities + Equity, using the sign convention where every
    `cumulative_balance` is stored as positive-of-that-account's-normal-
    balance (so a Liability's cumulative_balance of $380,000 means a
    $380,000 CREDIT balance — i.e. it ADDS to the liability side, not
    subtracts).

    Returns dict with total_assets, total_liabilities, total_equity,
    difference, and is_balanced (difference < $0.01).
    """
    total_assets      = snapshot[snapshot["type"] == "Asset"]["cumulative_balance"].sum()
    total_liabilities = snapshot[snapshot["type"] == "Liability"]["cumulative_balance"].sum()
    total_equity      = snapshot[snapshot["type"] == "Equity"]["cumulative_balance"].sum()

    # Contra-asset accounts (Allowance for Doubtful Accts 1003, Accumulated
    # Depreciation 1101, Accumulated Amortisation 1111) are CREDIT-normal
    # but typed "Asset" — their cumulative_balance is positive-of-credit,
    # so they must be SUBTRACTED from the debit-normal asset accounts to
    # get net Total Assets.
    contra_assets = snapshot[(snapshot["type"] == "Asset") & (snapshot["normal"] == "credit")]["cumulative_balance"].sum()
    debit_assets  = snapshot[(snapshot["type"] == "Asset") & (snapshot["normal"] == "debit")]["cumulative_balance"].sum()
    total_assets_net = round(debit_assets - contra_assets, 2)

    # Treasury Stock (3020) is debit-normal but typed "Equity" — same
    # subtraction logic applies on the equity side.
    contra_equity = snapshot[(snapshot["type"] == "Equity") & (snapshot["normal"] == "debit")]["cumulative_balance"].sum()
    credit_equity = snapshot[(snapshot["type"] == "Equity") & (snapshot["normal"] == "credit")]["cumulative_balance"].sum()
    total_equity_net = round(credit_equity - contra_equity, 2)

    difference = round(total_assets_net - (total_liabilities + total_equity_net), 2)

    return {
        "total_assets":      total_assets_net,
        "total_liabilities": round(total_liabilities, 2),
        "total_equity":      total_equity_net,
        "difference":        difference,
        "is_balanced":       abs(difference) < 0.01,
    }


# ── YoY helpers ───────────────────────────────────────────────────────

def prior_year_period(period: str) -> str:
    """Return the same month one year earlier, e.g. '2024-12' -> '2023-12'."""
    year, month = int(period[:4]), int(period[5:7])
    return f"{year - 1:04d}-{month:02d}"


def has_prior_year_data(period: str) -> bool:
    py = prior_year_period(period)
    return py in SIMULATION["periods"]

"""
cash_flow.py
=============
Phase 4 — Cash Flow Statement generation (Indirect Method).

The indirect method starts from Net Income and adjusts for:
  1. Non-cash charges added back (Depreciation, Amortisation)
  2. Changes in working capital accounts (the "use vs source" rule):
       - An INCREASE in a current ASSET is a USE of cash (subtract)
       - A DECREASE in a current ASSET is a SOURCE of cash (add)
       - An INCREASE in a current LIABILITY is a SOURCE of cash (add)
       - A DECREASE in a current LIABILITY is a USE of cash (subtract)

This yields Cash Flow from Operating Activities.

Investing and Financing activities are derived from the period-over-
period change in their respective Balance Sheet accounts (PP&E,
Intangibles, LT Investments for Investing; Debt and Equity accounts
for Financing) — this dataset has no separate capex/financing
transaction tags, so CFI/CFF are inferred from net BS movement, which
is the standard approach when a detailed capex/financing sub-ledger
isn't available.

    Net Income
    + Depreciation & Amortisation
    +/- Changes in Working Capital
    = Cash Flow from Operations (CFO)

    +/- Changes in PP&E, Intangibles, LT Investments
    = Cash Flow from Investing (CFI)

    +/- Changes in Debt, Common Stock, APIC, Treasury, Dividends
    = Cash Flow from Financing (CFF)

    CFO + CFI + CFF = Net Change in Cash
    Beginning Cash + Net Change in Cash = Ending Cash   (must tie to
    the Balance Sheet's actual cash balance for the period)
"""

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from src.statements.statement_builder import (
    get_period_balances, prior_year_period, has_prior_year_data
)
from src.statements.balance_sheet import build_balance_sheet
from src.statements.income_statement import build_income_statement, format_accounting, _line
from config.pipeline_config import SIMULATION


def _prior_period_in_sequence(period: str) -> str | None:
    """Return the period immediately preceding `period` in SIMULATION['periods'], or None if it's the first."""
    periods = SIMULATION["periods"]
    idx = periods.index(period)
    return periods[idx - 1] if idx > 0 else None


def build_cash_flow_statement(tb: pd.DataFrame, ob: pd.DataFrame, period: str) -> dict:
    """
    Build the Cash Flow Statement for `period` using the indirect
    method, comparing the Balance Sheet at the end of `period` against
    the Balance Sheet at the end of the PRECEDING period in sequence
    (month-over-month, not year-over-year — cash flow statements
    report flows for the stated period only).

    For the very first period in the dataset (2023-01), "prior" balances
    are the opening_balances.csv figures directly.
    """
    current_bs = build_balance_sheet(tb, ob, period)
    current_is = build_income_statement(tb, period)

    prior_period = _prior_period_in_sequence(period)
    if prior_period:
        prior_bs = build_balance_sheet(tb, ob, prior_period)
        prior_balances = prior_bs["balances"]
        beginning_cash = prior_balances["cash"]
    else:
        # First period — prior balances come from opening_balances.csv
        def ob_val(code: str) -> float:
            row = ob[ob["account_code"] == code]
            return float(row["opening_balance"].iloc[0]) if not row.empty else 0.0

        prior_balances = {
            "cash": ob_val("1001"), "ar_net": ob_val("1002") - ob_val("1003"),
            "inventory": ob_val("1010"), "prepaid": ob_val("1020"), "st_investments": ob_val("1030"),
            "ppe_net": ob_val("1100") - ob_val("1101"), "intangibles_net": ob_val("1110") - ob_val("1111"),
            "lt_investments": ob_val("1120"),
            "ap": ob_val("2001"), "accrued": ob_val("2002"), "deferred_revenue": ob_val("2003"),
            "st_debt": ob_val("2010"), "current_portion_lt_debt": ob_val("2011"), "tax_payable": ob_val("2020"),
            "lt_debt": ob_val("2100"), "deferred_tax": ob_val("2101"),
            "common_stock": ob_val("3001"), "apic": ob_val("3002"),
            "retained_earnings": ob_val("3010"), "treasury_stock": ob_val("3020"),
            "dividends": ob_val("3011"),
        }
        beginning_cash = prior_balances["cash"]

    curr = current_bs["balances"]
    lines = []

    # ── Operating Activities ──────────────────────────────────────────
    net_income = current_is["net_income"]
    lines.append(_line("CASH FLOW FROM OPERATING ACTIVITIES", None, indent=0))
    lines.append(_line("Net Income", net_income, indent=1))

    period_tb = get_period_balances(tb, period)
    depr_amt  = float(period_tb.loc[period_tb["account_code"] == "6030", "ending_balance"].sum())
    amort_amt = float(period_tb.loc[period_tb["account_code"] == "6031", "ending_balance"].sum())
    non_cash_addback = depr_amt + amort_amt
    if non_cash_addback:
        lines.append(_line("Depreciation & Amortisation", non_cash_addback, indent=1))

    wc_changes = {}
    wc_changes["Accounts Receivable"]      = -(curr["ar_net"] - prior_balances["ar_net"])
    wc_changes["Inventory"]                = -(curr["inventory"] - prior_balances["inventory"])
    wc_changes["Prepaid Expenses"]         = -(curr["prepaid"] - prior_balances["prepaid"])
    wc_changes["Accounts Payable"]         =  (curr["ap"] - prior_balances["ap"])
    wc_changes["Accrued Liabilities"]      =  (curr["accrued"] - prior_balances["accrued"])
    wc_changes["Deferred Revenue"]         =  (curr["deferred_revenue"] - prior_balances["deferred_revenue"])
    wc_changes["Income Taxes Payable"]     =  (curr["tax_payable"] - prior_balances["tax_payable"])

    lines.append(_line("Changes in Working Capital", None, indent=1))
    total_wc_change = 0.0
    for label, val in wc_changes.items():
        if abs(val) > 0.01:
            lines.append(_line(label, val, indent=2))
        total_wc_change += val

    cfo = net_income + non_cash_addback + total_wc_change
    lines.append(_line("Net Cash from Operating Activities", cfo, indent=0, is_subtotal=True))

    # ── Investing Activities ──────────────────────────────────────────
    lines.append(_line("CASH FLOW FROM INVESTING ACTIVITIES", None, indent=0))
    ppe_change   = (curr["ppe_net"] - prior_balances["ppe_net"]) + depr_amt
    intang_change= (curr["intangibles_net"] - prior_balances["intangibles_net"]) + amort_amt
    lt_inv_change= curr["lt_investments"] - prior_balances["lt_investments"]
    st_inv_change= curr["st_investments"] - prior_balances["st_investments"]

    capex = -ppe_change
    intang_invest = -intang_change
    lt_inv_invest = -lt_inv_change
    st_inv_invest = -st_inv_change

    if abs(capex) > 0.01:
        lines.append(_line("Purchases of Property, Plant & Equipment", capex, indent=1))
    if abs(intang_invest) > 0.01:
        lines.append(_line("Purchases of Intangible Assets", intang_invest, indent=1))
    if abs(lt_inv_invest) > 0.01:
        lines.append(_line("Purchases of Long-Term Investments", lt_inv_invest, indent=1))
    if abs(st_inv_invest) > 0.01:
        lines.append(_line("Purchases of Short-Term Investments", st_inv_invest, indent=1))

    cfi = capex + intang_invest + lt_inv_invest + st_inv_invest
    lines.append(_line("Net Cash from Investing Activities", cfi, indent=0, is_subtotal=True))

    # ── Financing Activities ───────────────────────────────────────────
    lines.append(_line("CASH FLOW FROM FINANCING ACTIVITIES", None, indent=0))
    st_debt_change      = curr["st_debt"] - prior_balances["st_debt"]
    curr_lt_debt_change = curr["current_portion_lt_debt"] - prior_balances["current_portion_lt_debt"]
    lt_debt_change       = curr["lt_debt"] - prior_balances["lt_debt"]
    common_stock_change  = curr["common_stock"] - prior_balances["common_stock"]
    apic_change          = curr["apic"] - prior_balances["apic"]
    treasury_change       = curr["treasury_stock"] - prior_balances["treasury_stock"]
    dividends_change      = curr["dividends"] - prior_balances["dividends"]

    debt_proceeds_repay = st_debt_change + curr_lt_debt_change + lt_debt_change
    equity_issuance      = common_stock_change + apic_change
    treasury_purchases    = -treasury_change
    dividends_paid         = -dividends_change   # increase in cumulative dividends declared = cash outflow

    if abs(debt_proceeds_repay) > 0.01:
        lines.append(_line("Proceeds from (Repayment of) Debt", debt_proceeds_repay, indent=1))
    if abs(equity_issuance) > 0.01:
        lines.append(_line("Proceeds from Issuance of Stock", equity_issuance, indent=1))
    if abs(treasury_purchases) > 0.01:
        lines.append(_line("Purchases of Treasury Stock", treasury_purchases, indent=1))
    if abs(dividends_paid) > 0.01:
        lines.append(_line("Dividends Paid", dividends_paid, indent=1))

    cff = debt_proceeds_repay + equity_issuance + treasury_purchases + dividends_paid
    lines.append(_line("Net Cash from Financing Activities", cff, indent=0, is_subtotal=True))

    # ── Reconciliation ───────────────────────────────────────────────
    net_change_in_cash = cfo + cfi + cff
    ending_cash_derived = beginning_cash + net_change_in_cash
    ending_cash_actual   = curr["cash"]

    lines.append(_line("Net Increase (Decrease) in Cash", net_change_in_cash, indent=0, is_subtotal=True))
    lines.append(_line("Cash, Beginning of Period", beginning_cash, indent=0))
    lines.append(_line("Cash, End of Period", ending_cash_derived, indent=0, is_subtotal=True))

    tie_out_diff = round(ending_cash_derived - ending_cash_actual, 2)
    if abs(tie_out_diff) > 0.01:
        raise ValueError(
            f"Cash Flow Statement does not tie to the Balance Sheet for {period}: "
            f"derived ending cash ${ending_cash_derived:,.2f} vs actual BS cash "
            f"${ending_cash_actual:,.2f} (diff=${tie_out_diff:,.2f}). This usually means "
            f"a Balance Sheet account moved without being captured in the CFO/CFI/CFF "
            f"reconciliation above (check for new accounts or untracked categories)."
        )

    return {
        "period":          period,
        "prior_period":    prior_period,
        "lines":           lines,
        "cfo":             round(cfo, 2),
        "cfi":             round(cfi, 2),
        "cff":             round(cff, 2),
        "net_change_in_cash": round(net_change_in_cash, 2),
        "beginning_cash":  round(beginning_cash, 2),
        "ending_cash":     round(ending_cash_derived, 2),
        "ties_to_balance_sheet": abs(tie_out_diff) < 0.01,
    }


def build_cash_flow_statement_with_yoy(tb: pd.DataFrame, ob: pd.DataFrame, period: str) -> dict:
    """
    Wrap build_cash_flow_statement() with a YoY comparison of CFO/CFI/CFF
    vs the same period one year prior.
    """
    current = build_cash_flow_statement(tb, ob, period)

    if not has_prior_year_data(period):
        current["yoy"] = None
        return current

    prior_year_p = prior_year_period(period)
    if _prior_period_in_sequence(prior_year_p) is None and prior_year_p != SIMULATION["periods"][0]:
        current["yoy"] = None
        return current

    prior = build_cash_flow_statement(tb, ob, prior_year_p)

    def variance(curr_val: float, prior_val: float) -> dict:
        delta = round(curr_val - prior_val, 2)
        pct = round(delta / abs(prior_val) * 100, 2) if prior_val else None
        return {"current": curr_val, "prior": prior_val, "delta": delta, "delta_pct": pct}

    current["yoy"] = {
        "prior_period": prior_year_p,
        "cfo": variance(current["cfo"], prior["cfo"]),
        "cfi": variance(current["cfi"], prior["cfi"]),
        "cff": variance(current["cff"], prior["cff"]),
    }
    return current


def format_cash_flow_statement_text(stmt: dict, company_name: str = "Acme Corp Ltd") -> str:
    """Render the Cash Flow Statement as plain accounting-style text."""
    lines_out = [
        f"{company_name}",
        f"STATEMENT OF CASH FLOWS — {stmt['period']}",
        "=" * 60,
        "",
    ]
    for line in stmt["lines"]:
        if line["value"] is None:
            lines_out.append(f"{line['label']}")
            continue
        prefix = "  " * line["indent"]
        label = line["label"].strip()
        formatted_val = line["formatted"]
        if line["is_subtotal"]:
            lines_out.append(f"{prefix}{'-'*max(1,40-len(prefix))}")
            lines_out.append(f"{prefix}{label:<32} {formatted_val:>13}")
        else:
            lines_out.append(f"{prefix}{label:<32} {formatted_val:>13}")

    lines_out.append("")
    lines_out.append("=" * 60)
    lines_out.append(f"Ties to Balance Sheet: {'✓ YES' if stmt['ties_to_balance_sheet'] else '✗ NO — investigate'}")

    if stmt.get("yoy"):
        yoy = stmt["yoy"]
        lines_out.append("")
        lines_out.append(f"YEAR-OVER-YEAR vs {yoy['prior_period']}")
        lines_out.append("-" * 60)
        for key, label in [("cfo", "Cash from Operations"), ("cfi", "Cash from Investing"), ("cff", "Cash from Financing")]:
            v = yoy[key]
            pct_str = f"{v['delta_pct']:+.1f}%" if v["delta_pct"] is not None else "n/a"
            lines_out.append(f"{label:<22} {format_accounting(v['delta']):>15}   ({pct_str})")

    return "\n".join(lines_out)

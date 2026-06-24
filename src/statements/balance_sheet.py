"""
balance_sheet.py
=================
Phase 4 — Balance Sheet generation.

Builds a formatted, classified Balance Sheet as of the END of a given
period, in standard GAAP order:

    ASSETS
        Current Assets (Cash, AR net of allowance, Inventory, Prepaid, ST Inv)
        Non-Current Assets (PP&E net, Intangibles net, LT Investments)
    Total Assets

    LIABILITIES
        Current Liabilities (AP, Accrued, Deferred Rev, ST Debt, Tax Payable)
        Non-Current Liabilities (LT Debt, Deferred Tax)
    Total Liabilities

    EQUITY
        Common Stock, APIC, Retained Earnings, less Treasury Stock
    Total Equity

    Total Liabilities + Equity            (must equal Total Assets)

Uses CUMULATIVE balances from statement_builder.get_balance_sheet_snapshot(),
correctly netting contra-accounts (Allowance for Doubtful Accounts,
Accumulated Depreciation/Amortisation, Treasury Stock) against their
paired accounts.
"""

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from src.statements.statement_builder import (
    get_balance_sheet_snapshot, check_accounting_equation,
    prior_year_period, has_prior_year_data
)
from src.statements.income_statement import format_accounting, _line


def build_balance_sheet(tb: pd.DataFrame, ob: pd.DataFrame, period: str) -> dict:
    """
    Build the full classified Balance Sheet as of end of `period`.

    Returns a dict with: period, lines, total_assets, total_liabilities,
    total_equity, is_balanced, snapshot (the raw per-account DataFrame
    for downstream use e.g. by cash_flow.py or ratios.py).
    """
    snapshot = get_balance_sheet_snapshot(tb, ob, period)

    def bal(code: str) -> float:
        row = snapshot[snapshot["account_code"] == code]
        return float(row["cumulative_balance"].iloc[0]) if not row.empty else 0.0

    lines = []

    # ── ASSETS ────────────────────────────────────────────────────────
    lines.append(_line("ASSETS", None, indent=0))
    lines.append(_line("Current Assets", None, indent=0))

    cash      = bal("1001")
    ar_gross  = bal("1002")
    allowance = bal("1003")   # credit-normal contra — stored positive-of-credit
    ar_net    = ar_gross - allowance
    inventory = bal("1010")
    prepaid   = bal("1020")
    st_inv    = bal("1030")

    lines.append(_line("Cash & Cash Equivalents", cash, indent=1))
    lines.append(_line("Accounts Receivable, net", ar_net, indent=1))
    lines.append(_line("Inventory", inventory, indent=1))
    lines.append(_line("Prepaid Expenses", prepaid, indent=1))
    lines.append(_line("Short-Term Investments", st_inv, indent=1))

    total_current_assets = cash + ar_net + inventory + prepaid + st_inv
    lines.append(_line("Total Current Assets", total_current_assets, indent=1, is_subtotal=True))

    lines.append(_line("Non-Current Assets", None, indent=0))
    ppe_gross   = bal("1100")
    acc_depr    = bal("1101")
    ppe_net     = ppe_gross - acc_depr
    intang_gross= bal("1110")
    acc_amort   = bal("1111")
    intang_net  = intang_gross - acc_amort
    lt_inv      = bal("1120")

    lines.append(_line("Property, Plant & Equipment, net", ppe_net, indent=1))
    lines.append(_line("Intangible Assets, net", intang_net, indent=1))
    lines.append(_line("Long-Term Investments", lt_inv, indent=1))

    total_noncurrent_assets = ppe_net + intang_net + lt_inv
    lines.append(_line("Total Non-Current Assets", total_noncurrent_assets, indent=1, is_subtotal=True))

    total_assets = total_current_assets + total_noncurrent_assets
    lines.append(_line("TOTAL ASSETS", total_assets, indent=0, is_subtotal=True))

    # ── LIABILITIES ───────────────────────────────────────────────────
    lines.append(_line("LIABILITIES", None, indent=0))
    lines.append(_line("Current Liabilities", None, indent=0))

    ap            = bal("2001")
    accrued       = bal("2002")
    deferred_rev  = bal("2003")
    st_debt       = bal("2010")
    curr_lt_debt  = bal("2011")
    tax_payable   = bal("2020")

    lines.append(_line("Accounts Payable", ap, indent=1))
    lines.append(_line("Accrued Liabilities", accrued, indent=1))
    lines.append(_line("Deferred Revenue", deferred_rev, indent=1))
    lines.append(_line("Short-Term Debt", st_debt, indent=1))
    lines.append(_line("Current Portion of LT Debt", curr_lt_debt, indent=1))
    lines.append(_line("Income Taxes Payable", tax_payable, indent=1))

    total_current_liab = ap + accrued + deferred_rev + st_debt + curr_lt_debt + tax_payable
    lines.append(_line("Total Current Liabilities", total_current_liab, indent=1, is_subtotal=True))

    lines.append(_line("Non-Current Liabilities", None, indent=0))
    lt_debt       = bal("2100")
    deferred_tax  = bal("2101")
    lines.append(_line("Long-Term Debt", lt_debt, indent=1))
    lines.append(_line("Deferred Tax Liability", deferred_tax, indent=1))

    total_noncurrent_liab = lt_debt + deferred_tax
    lines.append(_line("Total Non-Current Liabilities", total_noncurrent_liab, indent=1, is_subtotal=True))

    total_liabilities = total_current_liab + total_noncurrent_liab
    lines.append(_line("TOTAL LIABILITIES", total_liabilities, indent=0, is_subtotal=True))

    # ── EQUITY ────────────────────────────────────────────────────────
    lines.append(_line("EQUITY", None, indent=0))
    common_stock = bal("3001")
    apic         = bal("3002")
    retained_earnings = bal("3010")
    dividends    = bal("3011")   # debit-normal, reduces RE — already netted in RE roll-forward
    treasury     = bal("3020")   # debit-normal contra — subtract

    lines.append(_line("Common Stock", common_stock, indent=1))
    lines.append(_line("Additional Paid-In Capital", apic, indent=1))
    lines.append(_line("Retained Earnings", retained_earnings, indent=1))
    if treasury:
        lines.append(_line("Less: Treasury Stock", -treasury, indent=1))

    total_equity = common_stock + apic + retained_earnings - treasury
    lines.append(_line("TOTAL EQUITY", total_equity, indent=0, is_subtotal=True))

    total_liab_and_equity = total_liabilities + total_equity
    lines.append(_line("TOTAL LIABILITIES + EQUITY", total_liab_and_equity, indent=0, is_subtotal=True))

    # ── Cross-check ───────────────────────────────────────────────────
    canonical = check_accounting_equation(snapshot)
    if not canonical["is_balanced"]:
        raise ValueError(
            f"Balance Sheet does not balance for {period}: "
            f"Assets=${canonical['total_assets']:,.2f} vs "
            f"Liab+Equity=${canonical['total_liabilities']+canonical['total_equity']:,.2f} "
            f"(diff=${canonical['difference']:,.2f})"
        )
    if abs(total_assets - canonical["total_assets"]) > 0.01:
        raise ValueError(
            f"Balance Sheet total_assets (${total_assets:,.2f}) does not match "
            f"canonical check_accounting_equation() (${canonical['total_assets']:,.2f}) "
            f"for {period} — statement structure has drifted."
        )

    return {
        "period":             period,
        "lines":              lines,
        "total_assets":       round(total_assets, 2),
        "total_liabilities":  round(total_liabilities, 2),
        "total_equity":       round(total_equity, 2),
        "total_current_assets":     round(total_current_assets, 2),
        "total_current_liabilities":round(total_current_liab, 2),
        "is_balanced":        canonical["is_balanced"],
        "snapshot":           snapshot,
        # Individual balances exposed for ratios.py / cash_flow.py
        "balances": {
            "cash": cash, "ar_net": ar_net, "inventory": inventory,
            "prepaid": prepaid, "st_investments": st_inv,
            "ppe_net": ppe_net, "intangibles_net": intang_net, "lt_investments": lt_inv,
            "ap": ap, "accrued": accrued, "deferred_revenue": deferred_rev,
            "st_debt": st_debt, "current_portion_lt_debt": curr_lt_debt, "tax_payable": tax_payable,
            "lt_debt": lt_debt, "deferred_tax": deferred_tax,
            "common_stock": common_stock, "apic": apic,
            "retained_earnings": retained_earnings, "treasury_stock": treasury,
            "dividends": dividends,
        },
    }


def build_balance_sheet_with_yoy(tb: pd.DataFrame, ob: pd.DataFrame, period: str) -> dict:
    """Wrap build_balance_sheet() with a YoY comparison vs the same period one year prior."""
    current = build_balance_sheet(tb, ob, period)

    if not has_prior_year_data(period):
        current["yoy"] = None
        return current

    prior_period = prior_year_period(period)
    prior = build_balance_sheet(tb, ob, prior_period)

    def variance(curr_val: float, prior_val: float) -> dict:
        delta = round(curr_val - prior_val, 2)
        pct = round(delta / abs(prior_val) * 100, 2) if prior_val else None
        return {"current": curr_val, "prior": prior_val, "delta": delta, "delta_pct": pct}

    current["yoy"] = {
        "prior_period":      prior_period,
        "total_assets":      variance(current["total_assets"], prior["total_assets"]),
        "total_liabilities": variance(current["total_liabilities"], prior["total_liabilities"]),
        "total_equity":      variance(current["total_equity"], prior["total_equity"]),
    }
    return current


def format_balance_sheet_text(stmt: dict, company_name: str = "Acme Corp Ltd") -> str:
    """Render the Balance Sheet as plain accounting-style text."""
    lines_out = [
        f"{company_name}",
        f"BALANCE SHEET — As of {stmt['period']}",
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
    lines_out.append(f"Balance check: {'✓ BALANCED' if stmt['is_balanced'] else '✗ OUT OF BALANCE'}")

    if stmt.get("yoy"):
        yoy = stmt["yoy"]
        lines_out.append("")
        lines_out.append(f"YEAR-OVER-YEAR vs {yoy['prior_period']}")
        lines_out.append("-" * 60)
        for key, label in [
            ("total_assets", "Total Assets"),
            ("total_liabilities", "Total Liabilities"),
            ("total_equity", "Total Equity"),
        ]:
            v = yoy[key]
            pct_str = f"{v['delta_pct']:+.1f}%" if v["delta_pct"] is not None else "n/a"
            lines_out.append(f"{label:<20} {format_accounting(v['delta']):>15}   ({pct_str})")

    return "\n".join(lines_out)

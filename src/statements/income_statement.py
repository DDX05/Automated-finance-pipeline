"""
income_statement.py
====================
Phase 4 — Income Statement generation.

Builds a formatted, multi-line Income Statement for a given period,
in standard GAAP order:

    Revenue
        Net Revenue (Product + Service + Subscription, less Returns)
        Other Income
    Total Revenue
    Cost of Goods Sold
    Gross Profit                          (= Total Revenue - COGS)
    Operating Expenses (by subgroup)
    Operating Income / EBIT               (= Gross Profit - OpEx)
    Non-Operating Items (Interest Inc/Exp)
    Pretax Income / EBT
    Income Tax Expense
    Net Income                            (= EBT - Tax)

Includes:
    - GAAP-style accounting notation (negative values in parentheses)
    - Margin ratios at each subtotal (Gross Margin %, Operating Margin %,
      Net Margin %)
    - Year-over-Year variance vs the same period one year prior
      (both $ and % change), when prior-year data exists
"""

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from src.statements.statement_builder import (
    get_period_balances, get_net_income, prior_year_period, has_prior_year_data
)


def format_accounting(value: float, decimals: int = 0) -> str:
    """
    GAAP-style number formatting: negative values in parentheses,
    thousands separators, fixed decimal places. $0.00 displays as
    a plain zero, not ($0.00) or -$0.00.
    """
    value = round(value, decimals) + 0.0  # normalise -0.0
    if abs(value) < 10 ** (-decimals) / 2:
        return f"{0:,.{decimals}f}"
    if value < 0:
        return f"({abs(value):,.{decimals}f})"
    return f"{value:,.{decimals}f}"


def _line(label: str, value: float | None, indent: int = 0, is_subtotal: bool = False) -> dict:
    return {
        "label": ("  " * indent) + label,
        "value": round(value, 2) if value is not None else None,
        "formatted": format_accounting(value) if value is not None else "",
        "is_subtotal": is_subtotal,
        "indent": indent,
    }


def build_income_statement(tb: pd.DataFrame, period: str) -> dict:
    """
    Build the full Income Statement structure for one period.

    Returns a dict with:
        period, lines (list of line-item dicts in display order),
        net_income, total_revenue, gross_profit, operating_income,
        pretax_income, margins (dict of % margins at each subtotal)
    """
    period_tb = get_period_balances(tb, period)
    is_rows = period_tb[period_tb["statement"] == "IS"]

    def acct_val(code: str) -> float:
        row = is_rows[is_rows["account_code"] == code]
        return float(row["ending_balance"].iloc[0]) if not row.empty else 0.0

    def group_val(group: str, subgroup: str | None = None) -> float:
        mask = is_rows["group"] == group
        if subgroup:
            mask &= is_rows["subgroup"] == subgroup
        return float(is_rows[mask]["ending_balance"].sum())

    lines = []

    # ── Revenue section ───────────────────────────────────────────────
    product_rev      = acct_val("4001")
    service_rev       = acct_val("4002")
    subscription_rev  = acct_val("4003")
    returns_allow     = acct_val("4010")   # debit-normal, reduces revenue
    other_income      = acct_val("4020")

    net_revenue = product_rev + service_rev + subscription_rev - returns_allow

    lines.append(_line("Revenue", None, indent=0))
    lines.append(_line("Product Revenue", product_rev, indent=1))
    lines.append(_line("Service Revenue", service_rev, indent=1))
    lines.append(_line("Subscription Revenue", subscription_rev, indent=1))
    if returns_allow:
        lines.append(_line("Less: Sales Returns & Allowances", -returns_allow, indent=1))
    lines.append(_line("Net Revenue", net_revenue, indent=1, is_subtotal=True))
    lines.append(_line("Other Income", other_income, indent=1))

    total_revenue = net_revenue + other_income
    lines.append(_line("Total Revenue", total_revenue, indent=0, is_subtotal=True))

    # ── COGS & Gross Profit ───────────────────────────────────────────
    cogs = group_val("COGS")
    lines.append(_line("Cost of Goods Sold", -cogs, indent=0))

    gross_profit = total_revenue - cogs
    lines.append(_line("Gross Profit", gross_profit, indent=0, is_subtotal=True))

    # ── Operating Expenses (by subgroup) ─────────────────────────────
    lines.append(_line("Operating Expenses", None, indent=0))
    opex_subgroups = ["Personnel", "Facilities", "Sales & Marketing", "Non-Cash Charges", "General & Admin"]
    total_opex = 0.0
    for sg in opex_subgroups:
        sg_val = group_val("Operating Expenses", sg)
        if sg_val:
            lines.append(_line(sg, sg_val, indent=1))
            total_opex += sg_val
    lines.append(_line("Total Operating Expenses", total_opex, indent=1, is_subtotal=True))

    operating_income = gross_profit - total_opex
    lines.append(_line("Operating Income (EBIT)", operating_income, indent=0, is_subtotal=True))

    # ── Non-Operating ─────────────────────────────────────────────────
    interest_income = acct_val("7001")
    interest_expense = acct_val("7002")
    lines.append(_line("Non-Operating Items", None, indent=0))
    if interest_income:
        lines.append(_line("Interest Income", interest_income, indent=1))
    if interest_expense:
        lines.append(_line("Interest Expense", -interest_expense, indent=1))

    pretax_income = operating_income + interest_income - interest_expense
    lines.append(_line("Pretax Income (EBT)", pretax_income, indent=0, is_subtotal=True))

    # ── Tax & Net Income ──────────────────────────────────────────────
    tax_expense = acct_val("7010")
    lines.append(_line("Income Tax Expense", -tax_expense, indent=0))

    net_income = pretax_income - tax_expense
    lines.append(_line("Net Income", net_income, indent=0, is_subtotal=True))

    # Cross-check against the authoritative get_net_income() helper —
    # these MUST agree; a mismatch would mean this statement's manual
    # subtotal chain has drifted from the canonical calculation.
    canonical_ni = get_net_income(tb, period)
    if abs(net_income - canonical_ni) > 0.01:
        raise ValueError(
            f"Income Statement net_income (${net_income:,.2f}) does not match "
            f"canonical get_net_income() (${canonical_ni:,.2f}) for {period} — "
            f"statement structure has drifted from the IS account universe."
        )

    margins = {
        "gross_margin_pct":     round(gross_profit / total_revenue * 100, 2) if total_revenue else None,
        "operating_margin_pct": round(operating_income / total_revenue * 100, 2) if total_revenue else None,
        "net_margin_pct":       round(net_income / total_revenue * 100, 2) if total_revenue else None,
    }

    return {
        "period":            period,
        "lines":             lines,
        "total_revenue":     round(total_revenue, 2),
        "gross_profit":      round(gross_profit, 2),
        "operating_income":  round(operating_income, 2),
        "pretax_income":     round(pretax_income, 2),
        "net_income":        round(net_income, 2),
        "margins":           margins,
    }


def build_income_statement_with_yoy(tb: pd.DataFrame, period: str) -> dict:
    """
    Wrap build_income_statement() with a Year-over-Year comparison
    against the same period one year earlier, when that period exists
    in the dataset. Adds a 'yoy' key with prior_period, and per-key
    variance ($ and %) for total_revenue, gross_profit,
    operating_income, pretax_income, net_income.
    """
    current = build_income_statement(tb, period)

    if not has_prior_year_data(period):
        current["yoy"] = None
        return current

    prior_period = prior_year_period(period)
    prior = build_income_statement(tb, prior_period)

    def variance(curr_val: float, prior_val: float) -> dict:
        delta = round(curr_val - prior_val, 2)
        pct = round(delta / abs(prior_val) * 100, 2) if prior_val else None
        return {"current": curr_val, "prior": prior_val, "delta": delta, "delta_pct": pct}

    current["yoy"] = {
        "prior_period":      prior_period,
        "total_revenue":     variance(current["total_revenue"], prior["total_revenue"]),
        "gross_profit":      variance(current["gross_profit"], prior["gross_profit"]),
        "operating_income":  variance(current["operating_income"], prior["operating_income"]),
        "pretax_income":     variance(current["pretax_income"], prior["pretax_income"]),
        "net_income":        variance(current["net_income"], prior["net_income"]),
    }
    return current


def format_income_statement_text(stmt: dict, company_name: str = "Acme Corp Ltd") -> str:
    """Render the Income Statement as plain accounting-style text."""
    lines_out = [
        f"{company_name}",
        f"INCOME STATEMENT — {stmt['period']}",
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
            lines_out.append(f"{prefix}{label:<30} {formatted_val:>15}")
        else:
            lines_out.append(f"{prefix}{label:<30} {formatted_val:>15}")

    lines_out.append("")
    lines_out.append("=" * 60)
    m = stmt["margins"]
    lines_out.append(f"Gross Margin:      {m['gross_margin_pct']:>6.1f}%" if m['gross_margin_pct'] is not None else "Gross Margin:      n/a")
    lines_out.append(f"Operating Margin:  {m['operating_margin_pct']:>6.1f}%" if m['operating_margin_pct'] is not None else "Operating Margin:  n/a")
    lines_out.append(f"Net Margin:        {m['net_margin_pct']:>6.1f}%" if m['net_margin_pct'] is not None else "Net Margin:        n/a")

    if stmt.get("yoy"):
        yoy = stmt["yoy"]
        lines_out.append("")
        lines_out.append(f"YEAR-OVER-YEAR vs {yoy['prior_period']}")
        lines_out.append("-" * 60)
        for key, label in [
            ("total_revenue", "Total Revenue"),
            ("gross_profit", "Gross Profit"),
            ("operating_income", "Operating Income"),
            ("pretax_income", "Pretax Income"),
            ("net_income", "Net Income"),
        ]:
            v = yoy[key]
            pct_str = f"{v['delta_pct']:+.1f}%" if v["delta_pct"] is not None else "n/a"
            lines_out.append(f"{label:<20} {format_accounting(v['delta']):>15}   ({pct_str})")

    return "\n".join(lines_out)

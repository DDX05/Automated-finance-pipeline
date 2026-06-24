"""
ratios.py
==========
Phase 4 — Financial ratio & KPI computation.

Calculates the standard ratios called for in the project brief plus a
handful of complementary metrics that round out a board-ready ratio
package. All ratios are computed from a single period's Income
Statement + Balance Sheet, so they can be called for any period once
those two statements exist.

Categories:
    Liquidity     — Current Ratio, Quick Ratio, Working Capital
    Leverage      — Debt-to-Equity, Debt-to-Assets
    Profitability — Gross/Operating/Net Margin, ROA, ROE
    Efficiency    — DSO (Days Sales Outstanding), DPO (Days Payable Outstanding)
"""

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from src.statements.income_statement import build_income_statement
from src.statements.balance_sheet import build_balance_sheet
from src.statements.statement_builder import prior_year_period, has_prior_year_data
from config.pipeline_config import SIMULATION


def _safe_div(numerator: float, denominator: float) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def compute_ratios(tb: pd.DataFrame, ob: pd.DataFrame, period: str) -> dict:
    """
    Compute the full ratio package for one period.

    Returns a nested dict: {category: {ratio_name: value}}, plus a
    flat 'headline' dict surfacing the three ratios the brief calls
    out by name (Debt-to-Equity, Current Ratio, Operating Margin).
    """
    is_stmt = build_income_statement(tb, period)
    bs_stmt = build_balance_sheet(tb, ob, period)
    bal = bs_stmt["balances"]

    # ── Liquidity ──────────────────────────────────────────────────
    current_assets      = bs_stmt["total_current_assets"]
    current_liabilities  = bs_stmt["total_current_liabilities"]
    quick_assets          = bal["cash"] + bal["ar_net"] + bal["st_investments"]  # excludes inventory & prepaid

    liquidity = {
        "current_ratio":   _safe_div(current_assets, current_liabilities),
        "quick_ratio":     _safe_div(quick_assets, current_liabilities),
        "working_capital": round(current_assets - current_liabilities, 2),
    }

    # ── Leverage ───────────────────────────────────────────────────
    total_debt = bal["st_debt"] + bal["current_portion_lt_debt"] + bal["lt_debt"]
    total_liabilities = bs_stmt["total_liabilities"]
    total_equity        = bs_stmt["total_equity"]
    total_assets          = bs_stmt["total_assets"]

    leverage = {
        "debt_to_equity":    _safe_div(total_liabilities, total_equity),
        "debt_to_equity_interest_bearing_only": _safe_div(total_debt, total_equity),
        "debt_to_assets":    _safe_div(total_liabilities, total_assets),
    }

    # ── Profitability ──────────────────────────────────────────────
    roa = _safe_div(is_stmt["net_income"], total_assets)
    roe = _safe_div(is_stmt["net_income"], total_equity)
    profitability = {
        "gross_margin_pct":     is_stmt["margins"]["gross_margin_pct"],
        "operating_margin_pct": is_stmt["margins"]["operating_margin_pct"],
        "net_margin_pct":       is_stmt["margins"]["net_margin_pct"],
        "return_on_assets_pct": round(roa * 100, 2) if roa is not None else None,
        "return_on_equity_pct": round(roe * 100, 2) if roe is not None else None,
    }

    # ── Efficiency (DSO / DPO) ────────────────────────────────────────
    # Days Sales Outstanding: how many days of revenue are tied up in AR.
    # Days Payable Outstanding: how many days of COGS are owed to vendors.
    # Both use a 30-day single-period convention (these are monthly
    # statements, not annual) — DSO = AR / (Revenue/30), DPO = AP / (COGS/30).
    days_in_period = 30
    revenue_per_day = is_stmt["total_revenue"] / days_in_period if is_stmt["total_revenue"] else None
    cogs_amt = is_stmt["total_revenue"] - is_stmt["gross_profit"]
    cogs_per_day = cogs_amt / days_in_period if cogs_amt else None

    efficiency = {
        "days_sales_outstanding": round(bal["ar_net"] / revenue_per_day, 1) if revenue_per_day else None,
        "days_payable_outstanding": round(bal["ap"] / cogs_per_day, 1) if cogs_per_day else None,
    }

    headline = {
        "debt_to_equity":       leverage["debt_to_equity"],
        "current_ratio":        liquidity["current_ratio"],
        "operating_margin_pct": profitability["operating_margin_pct"],
    }

    return {
        "period":        period,
        "liquidity":      liquidity,
        "leverage":       leverage,
        "profitability":  profitability,
        "efficiency":     efficiency,
        "headline":       headline,
    }


def compute_ratios_with_yoy(tb: pd.DataFrame, ob: pd.DataFrame, period: str) -> dict:
    """Wrap compute_ratios() with a YoY comparison of the headline ratios."""
    current = compute_ratios(tb, ob, period)

    if not has_prior_year_data(period):
        current["yoy"] = None
        return current

    prior_period = prior_year_period(period)
    prior = compute_ratios(tb, ob, prior_period)

    def variance(curr_val, prior_val) -> dict:
        if curr_val is None or prior_val is None:
            return {"current": curr_val, "prior": prior_val, "delta": None, "delta_pct": None}
        delta = round(curr_val - prior_val, 4)
        pct = round(delta / abs(prior_val) * 100, 2) if prior_val else None
        return {"current": curr_val, "prior": prior_val, "delta": delta, "delta_pct": pct}

    current["yoy"] = {
        "prior_period":  prior_period,
        "debt_to_equity":       variance(current["headline"]["debt_to_equity"], prior["headline"]["debt_to_equity"]),
        "current_ratio":        variance(current["headline"]["current_ratio"], prior["headline"]["current_ratio"]),
        "operating_margin_pct": variance(current["headline"]["operating_margin_pct"], prior["headline"]["operating_margin_pct"]),
    }
    return current


def build_ratio_trend(tb: pd.DataFrame, ob: pd.DataFrame, periods: list[str] | None = None) -> pd.DataFrame:
    """
    Build a tidy DataFrame of headline + key supporting ratios across
    every period — the natural input for charting a ratio trend line
    or for the HTML/Excel dashboards in Phase 5.
    """
    periods = periods or SIMULATION["periods"]
    rows = []
    for period in periods:
        r = compute_ratios(tb, ob, period)
        rows.append({
            "period": period,
            "current_ratio":        r["liquidity"]["current_ratio"],
            "quick_ratio":          r["liquidity"]["quick_ratio"],
            "working_capital":      r["liquidity"]["working_capital"],
            "debt_to_equity":       r["leverage"]["debt_to_equity"],
            "debt_to_assets":       r["leverage"]["debt_to_assets"],
            "gross_margin_pct":     r["profitability"]["gross_margin_pct"],
            "operating_margin_pct": r["profitability"]["operating_margin_pct"],
            "net_margin_pct":       r["profitability"]["net_margin_pct"],
            "return_on_equity_pct": r["profitability"]["return_on_equity_pct"],
            "days_sales_outstanding":   r["efficiency"]["days_sales_outstanding"],
            "days_payable_outstanding": r["efficiency"]["days_payable_outstanding"],
        })
    return pd.DataFrame(rows)


def format_ratios_text(ratios: dict, company_name: str = "Acme Corp Ltd") -> str:
    """Render the ratio package as plain text."""
    lines = [
        f"{company_name}",
        f"FINANCIAL RATIOS — {ratios['period']}",
        "=" * 56,
        "",
        "LIQUIDITY",
        f"  Current Ratio:        {ratios['liquidity']['current_ratio']}",
        f"  Quick Ratio:          {ratios['liquidity']['quick_ratio']}",
        f"  Working Capital:      ${ratios['liquidity']['working_capital']:,.2f}",
        "",
        "LEVERAGE",
        f"  Debt-to-Equity:       {ratios['leverage']['debt_to_equity']}",
        f"  Debt-to-Assets:       {ratios['leverage']['debt_to_assets']}",
        "",
        "PROFITABILITY",
        f"  Gross Margin:         {ratios['profitability']['gross_margin_pct']}%",
        f"  Operating Margin:     {ratios['profitability']['operating_margin_pct']}%",
        f"  Net Margin:           {ratios['profitability']['net_margin_pct']}%",
        f"  Return on Assets:     {ratios['profitability']['return_on_assets_pct']}%",
        f"  Return on Equity:     {ratios['profitability']['return_on_equity_pct']}%",
        "",
        "EFFICIENCY",
        f"  Days Sales Outstanding:    {ratios['efficiency']['days_sales_outstanding']} days",
        f"  Days Payable Outstanding:  {ratios['efficiency']['days_payable_outstanding']} days",
    ]

    if ratios.get("yoy"):
        yoy = ratios["yoy"]
        lines.append("")
        lines.append(f"YEAR-OVER-YEAR vs {yoy['prior_period']}")
        lines.append("-" * 56)
        for key, label in [
            ("debt_to_equity", "Debt-to-Equity"),
            ("current_ratio", "Current Ratio"),
            ("operating_margin_pct", "Operating Margin %"),
        ]:
            v = yoy[key]
            if v["delta"] is None:
                lines.append(f"  {label:<22} n/a")
            else:
                pct_str = f"{v['delta_pct']:+.1f}%" if v["delta_pct"] is not None else "n/a"
                lines.append(f"  {label:<22} {v['current']} (prior: {v['prior']}, Δ {v['delta']:+.4f}, {pct_str})")

    return "\n".join(lines)

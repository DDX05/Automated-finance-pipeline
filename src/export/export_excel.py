"""
export_excel.py
================
Phase 5 — Excel export

Produces a boardroom-quality workbook with 6 tabs:

  1. Income Statement   — GAAP-format with YoY variance column
  2. Balance Sheet      — Classified, with YoY variance column
  3. Cash Flow          — Indirect method, with YoY variance column
  4. Key Ratios         — Headline + supporting ratios with YoY
  5. 24-Month Trend     — Full ratio trend table, ready for charting
  6. Recon Summary      — Bank reconciliation period summary

Formatting conventions:
  - Navy/teal brand palette matching the PDF report
  - Parentheses for negative values (GAAP convention)
  - Frozen panes, auto-filters on data tabs
  - Subtotal rows bold with a top border
  - Section-header rows shaded
"""

import sys
from pathlib import Path
from datetime import datetime

import pandas as pd
import xlsxwriter
from sqlalchemy import create_engine

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from config.pipeline_config import DB_PATH, REPORTS, SIMULATION, COMPANY
from src.statements.income_statement import build_income_statement_with_yoy
from src.statements.balance_sheet import build_balance_sheet_with_yoy
from src.statements.cash_flow import build_cash_flow_statement_with_yoy
from src.statements.ratios import compute_ratios_with_yoy, build_ratio_trend


# ── Palette ────────────────────────────────────────────────────────────
NAVY       = "#1B3A6B"
TEAL       = "#0E7C7B"
LIGHT_BLUE = "#EAF2FF"
MID_BLUE   = "#D0E4FF"
WHITE      = "#FFFFFF"
LIGHT_GREY = "#F5F5F5"
DARK_GREY  = "#333333"
RED        = "#C0392B"


def _fmt_val(wb, val, negative_in_parens=True):
    """Return the accounting-style number format string for XlsxWriter."""
    return '#,##0_);[Red](#,##0)'


def build_workbook(tb: pd.DataFrame, ob: pd.DataFrame, period: str, out_path: Path):
    """
    Build the full Excel workbook and write to `out_path`.
    Returns out_path for chaining.
    """
    wb = xlsxwriter.Workbook(str(out_path))

    # ── Define reusable formats ────────────────────────────────────────
    def fmt(**kw):
        defaults = {"font_name": "Calibri", "font_size": 10, "valign": "vcenter"}
        defaults.update(kw)
        return wb.add_format(defaults)

    # Core formats
    f_title       = fmt(font_size=16, bold=True, font_color=NAVY)
    f_subtitle    = fmt(font_size=11, font_color="#555555", italic=True)
    f_header      = fmt(bold=True, font_color=WHITE, bg_color=NAVY, align="center", border=1)
    f_section     = fmt(bold=True, font_color=WHITE, bg_color=TEAL, indent=0)
    f_subsection  = fmt(bold=True, font_color=NAVY, bg_color=LIGHT_BLUE, indent=1)
    f_label       = fmt(indent=2)
    f_label_sub   = fmt(indent=3)
    f_subtotal    = fmt(bold=True, top=2, num_format='#,##0_);[Red](#,##0)')
    f_number      = fmt(num_format='#,##0_);[Red](#,##0)')
    f_number_neg  = fmt(num_format='#,##0_);[Red](#,##0)', font_color=RED)
    f_pct         = fmt(num_format='0.0"%"')
    f_pct_bold    = fmt(num_format='0.0"%"', bold=True)
    f_ratio       = fmt(num_format='0.00')
    f_ratio_bold  = fmt(num_format='0.00', bold=True)
    f_variance_pos= fmt(num_format='0.0"%"', font_color=TEAL, bold=True)
    f_variance_neg= fmt(num_format='0.0"%"', font_color=RED, bold=True)
    f_stripe      = fmt(bg_color=LIGHT_GREY, num_format='#,##0_);[Red](#,##0)')
    f_stripe_lbl  = fmt(bg_color=LIGHT_GREY, indent=2)
    f_date        = fmt(font_color="#666666", italic=True, font_size=9)

    def write_header_block(ws, row, title, subtitle, period_label, prior_label=None):
        """Write a standard 3-row header block at the top of each sheet."""
        ws.set_row(row,     24)
        ws.set_row(row + 1, 16)
        ws.set_row(row + 2, 14)
        ws.write(row,     0, title,     f_title)
        ws.write(row + 1, 0, subtitle,  f_subtitle)
        ws.write(row + 2, 0, f"Period: {period_label}", f_date)
        return row + 4  # return first data row

    def write_yoy_col_headers(ws, row, col_curr, period, prior_period):
        ws.write(row, col_curr,     period,       f_header)
        ws.write(row, col_curr + 1, prior_period, f_header)
        ws.write(row, col_curr + 2, "Δ $",         f_header)
        ws.write(row, col_curr + 3, "Δ %",         f_header)

    # ── TAB 1: Income Statement ────────────────────────────────────────
    is_stmt = build_income_statement_with_yoy(tb, period)
    yoy_is  = is_stmt.get("yoy")

    ws_is = wb.add_worksheet("Income Statement")
    ws_is.set_column("A:A", 36)
    ws_is.set_column("B:B", 16)
    ws_is.set_column("C:C", 16)
    ws_is.set_column("D:D", 14)
    ws_is.set_column("E:E", 10)
    ws_is.hide_gridlines(2)

    row = write_header_block(ws_is, 0, COMPANY["name"], "Income Statement", period)

    prior_period = yoy_is["prior_period"] if yoy_is else "N/A"
    ws_is.write(row, 0, "Line Item", f_header)
    write_yoy_col_headers(ws_is, row, 1, period, prior_period)
    row += 1
    ws_is.freeze_panes(row, 0)

    # Build prior-period lookup from a plain (non-YoY) statement
    prior_is = build_income_statement_with_yoy(tb, prior_period) if yoy_is else None
    prior_vals = {ln["label"].strip(): ln["value"] for ln in prior_is["lines"]} if prior_is else {}

    for i, line in enumerate(is_stmt["lines"]):
        label = line["label"].strip()
        val   = line["value"]
        prior = prior_vals.get(label)

        is_section = val is None
        use_stripe = (i % 2 == 0) and not line["is_subtotal"] and not is_section

        if is_section:
            ws_is.write(row, 0, label, f_section)
            for c in range(1, 5):
                ws_is.write(row, c, None, f_section)
        elif line["is_subtotal"]:
            ws_is.write(row, 0, label, f_subtotal)
            ws_is.write(row, 1, val,   f_subtotal)
            if prior is not None:
                delta  = val - prior
                ws_is.write(row, 2, prior, f_subtotal)
                ws_is.write(row, 3, delta, f_subtotal)
                if prior != 0:
                    pct = delta / abs(prior) * 100
                    ws_is.write(row, 4, pct, f_pct_bold)
        else:
            lbl_fmt = f_stripe_lbl if use_stripe else f_label
            num_fmt = f_stripe    if use_stripe else f_number
            ws_is.write(row, 0, label, lbl_fmt)
            ws_is.write(row, 1, val,   num_fmt)
            if prior is not None:
                delta = val - prior
                ws_is.write(row, 2, prior, num_fmt)
                ws_is.write(row, 3, delta, num_fmt)
                if prior != 0:
                    pct = delta / abs(prior) * 100
                    ws_is.write(row, 4, pct, f_pct)
        row += 1

    # Margin summary block
    row += 1
    ws_is.write(row, 0, "MARGIN SUMMARY", f_subsection)
    row += 1
    m = is_stmt["margins"]
    for label, val in [("Gross Margin", m["gross_margin_pct"]),
                        ("Operating Margin", m["operating_margin_pct"]),
                        ("Net Margin", m["net_margin_pct"])]:
        if val is not None:
            ws_is.write(row, 0, label,  f_label)
            ws_is.write(row, 1, val,    f_pct)
        row += 1

    # ── TAB 2: Balance Sheet ───────────────────────────────────────────
    bs_stmt  = build_balance_sheet_with_yoy(tb, ob, period)
    yoy_bs   = bs_stmt.get("yoy")
    prior_bs = build_balance_sheet_with_yoy(tb, ob, yoy_bs["prior_period"]) if yoy_bs else None
    prior_bs_vals = {ln["label"].strip(): ln["value"] for ln in prior_bs["lines"]} if prior_bs else {}

    ws_bs = wb.add_worksheet("Balance Sheet")
    ws_bs.set_column("A:A", 38)
    ws_bs.set_column("B:E", 15)
    ws_bs.hide_gridlines(2)

    row = write_header_block(ws_bs, 0, COMPANY["name"], "Balance Sheet (as of end of period)", period)
    ws_bs.write(row, 0, "Line Item", f_header)
    write_yoy_col_headers(ws_bs, row, 1, period, yoy_bs["prior_period"] if yoy_bs else "N/A")
    row += 1
    ws_bs.freeze_panes(row, 0)

    for i, line in enumerate(bs_stmt["lines"]):
        label = line["label"].strip()
        val   = line["value"]
        prior = prior_bs_vals.get(label)
        is_section = val is None
        use_stripe = (i % 2 == 0) and not line["is_subtotal"] and not is_section

        if is_section:
            ws_bs.write(row, 0, label, f_section)
            for c in range(1, 5): ws_bs.write(row, c, None, f_section)
        elif line["is_subtotal"]:
            ws_bs.write(row, 0, label, f_subtotal)
            ws_bs.write(row, 1, val,   f_subtotal)
            if prior is not None:
                delta = val - prior
                ws_bs.write(row, 2, prior, f_subtotal)
                ws_bs.write(row, 3, delta, f_subtotal)
                if prior != 0:
                    ws_bs.write(row, 4, delta / abs(prior) * 100, f_pct_bold)
        else:
            ws_bs.write(row, 0, label, f_stripe_lbl if use_stripe else f_label)
            ws_bs.write(row, 1, val,   f_stripe     if use_stripe else f_number)
            if prior is not None:
                delta = val - prior
                ws_bs.write(row, 2, prior, f_stripe if use_stripe else f_number)
                ws_bs.write(row, 3, delta, f_stripe if use_stripe else f_number)
                if prior != 0:
                    ws_bs.write(row, 4, delta / abs(prior) * 100, f_pct)
        row += 1

    # ── TAB 3: Cash Flow ──────────────────────────────────────────────
    cf_stmt  = build_cash_flow_statement_with_yoy(tb, ob, period)
    yoy_cf   = cf_stmt.get("yoy")
    prior_cf = build_cash_flow_statement_with_yoy(tb, ob, yoy_cf["prior_period"]) if yoy_cf else None
    prior_cf_vals = {ln["label"].strip(): ln["value"] for ln in prior_cf["lines"]} if prior_cf else {}

    ws_cf = wb.add_worksheet("Cash Flow")
    ws_cf.set_column("A:A", 42)
    ws_cf.set_column("B:E", 15)
    ws_cf.hide_gridlines(2)

    row = write_header_block(ws_cf, 0, COMPANY["name"], "Statement of Cash Flows (Indirect Method)", period)
    ws_cf.write(row, 0, "Line Item", f_header)
    write_yoy_col_headers(ws_cf, row, 1, period, yoy_cf["prior_period"] if yoy_cf else "N/A")
    row += 1
    ws_cf.freeze_panes(row, 0)

    for i, line in enumerate(cf_stmt["lines"]):
        label = line["label"].strip()
        val   = line["value"]
        prior = prior_cf_vals.get(label)
        is_section = val is None
        use_stripe = (i % 2 == 0) and not line["is_subtotal"] and not is_section

        if is_section:
            ws_cf.write(row, 0, label, f_section)
            for c in range(1, 5): ws_cf.write(row, c, None, f_section)
        elif line["is_subtotal"]:
            ws_cf.write(row, 0, label, f_subtotal)
            ws_cf.write(row, 1, val,   f_subtotal)
            if prior is not None:
                delta = val - prior
                ws_cf.write(row, 2, prior, f_subtotal)
                ws_cf.write(row, 3, delta, f_subtotal)
                if prior != 0:
                    ws_cf.write(row, 4, delta / abs(prior) * 100, f_pct_bold)
        else:
            ws_cf.write(row, 0, label, f_stripe_lbl if use_stripe else f_label)
            ws_cf.write(row, 1, val,   f_stripe     if use_stripe else f_number)
            if prior is not None:
                delta = val - prior
                ws_cf.write(row, 2, prior, f_stripe if use_stripe else f_number)
                ws_cf.write(row, 3, delta, f_stripe if use_stripe else f_number)
                if prior != 0:
                    ws_cf.write(row, 4, delta / abs(prior) * 100, f_pct)
        row += 1

    # ── TAB 4: Key Ratios ─────────────────────────────────────────────
    ratios = compute_ratios_with_yoy(tb, ob, period)
    yoy_r  = ratios.get("yoy")
    prior_r = compute_ratios_with_yoy(tb, ob, yoy_r["prior_period"]) if yoy_r else None

    ws_r = wb.add_worksheet("Key Ratios")
    ws_r.set_column("A:A", 30)
    ws_r.set_column("B:D", 15)
    ws_r.hide_gridlines(2)

    row = write_header_block(ws_r, 0, COMPANY["name"], "Financial Ratios & KPIs", period)
    ws_r.write(row, 0, "Ratio",   f_header)
    ws_r.write(row, 1, period,    f_header)
    ws_r.write(row, 2, yoy_r["prior_period"] if yoy_r else "N/A", f_header)
    ws_r.write(row, 3, "Δ",       f_header)
    row += 1
    ws_r.freeze_panes(row, 0)

    def write_ratio_section(section_label, pairs):
        nonlocal row
        ws_r.write(row, 0, section_label, f_section)
        for c in range(1, 4): ws_r.write(row, c, None, f_section)
        row += 1
        for label, curr_val, prior_val, is_pct in pairs:
            num_f = f_pct    if is_pct else f_ratio
            num_fb = f_pct_bold if is_pct else f_ratio_bold
            ws_r.write(row, 0, label, f_label)
            if curr_val is not None:
                ws_r.write(row, 1, curr_val, num_f)
            if prior_val is not None:
                ws_r.write(row, 2, prior_val, num_f)
                if curr_val is not None:
                    delta = curr_val - prior_val
                    ws_r.write(row, 3, delta, f_variance_pos if delta >= 0 else f_variance_neg)
            row += 1

    def rv(cat, key):
        return ratios[cat].get(key)
    def pv(cat, key):
        return prior_r[cat].get(key) if prior_r else None

    write_ratio_section("LIQUIDITY", [
        ("Current Ratio",   rv("liquidity","current_ratio"),   pv("liquidity","current_ratio"),   False),
        ("Quick Ratio",     rv("liquidity","quick_ratio"),      pv("liquidity","quick_ratio"),      False),
        ("Working Capital ($)", rv("liquidity","working_capital"), pv("liquidity","working_capital"), False),
    ])
    write_ratio_section("LEVERAGE", [
        ("Debt-to-Equity",  rv("leverage","debt_to_equity"),   pv("leverage","debt_to_equity"),   False),
        ("Debt-to-Assets",  rv("leverage","debt_to_assets"),   pv("leverage","debt_to_assets"),   False),
    ])
    write_ratio_section("PROFITABILITY", [
        ("Gross Margin %",     rv("profitability","gross_margin_pct"),     pv("profitability","gross_margin_pct"),     True),
        ("Operating Margin %", rv("profitability","operating_margin_pct"), pv("profitability","operating_margin_pct"), True),
        ("Net Margin %",       rv("profitability","net_margin_pct"),       pv("profitability","net_margin_pct"),       True),
        ("Return on Assets %", rv("profitability","return_on_assets_pct"), pv("profitability","return_on_assets_pct"), True),
        ("Return on Equity %", rv("profitability","return_on_equity_pct"), pv("profitability","return_on_equity_pct"), True),
    ])
    write_ratio_section("EFFICIENCY", [
        ("Days Sales Outstanding",   rv("efficiency","days_sales_outstanding"),   pv("efficiency","days_sales_outstanding"),   False),
        ("Days Payable Outstanding", rv("efficiency","days_payable_outstanding"),  pv("efficiency","days_payable_outstanding"),  False),
    ])

    # ── TAB 5: 24-Month Trend ─────────────────────────────────────────
    trend = build_ratio_trend(tb, ob)
    ws_tr = wb.add_worksheet("24-Month Trend")
    ws_tr.hide_gridlines(2)
    ws_tr.set_column("A:A", 12)
    ws_tr.set_column("B:L", 14)

    row = 0
    ws_tr.write(row, 0, COMPANY["name"], f_title); row += 1
    ws_tr.write(row, 0, "24-Month Ratio Trend", f_subtitle); row += 2

    headers = ["Period","Current Ratio","Quick Ratio","Working Capital",
               "Debt/Equity","Debt/Assets","Gross Margin%","Op Margin%",
               "Net Margin%","ROE%","DSO","DPO"]
    for c, h in enumerate(headers):
        ws_tr.write(row, c, h, f_header)
    row += 1
    ws_tr.freeze_panes(row, 0)
    ws_tr.autofilter(row - 1, 0, row - 1 + len(trend), len(headers) - 1)

    for i, (_, tr_row) in enumerate(trend.iterrows()):
        use_stripe = i % 2 == 0
        bg = fmt(bg_color=LIGHT_GREY) if use_stripe else fmt()
        ws_tr.write(row, 0,  tr_row["period"],                    bg)
        ws_tr.write(row, 1,  tr_row["current_ratio"],             f_stripe if use_stripe else f_ratio)
        ws_tr.write(row, 2,  tr_row["quick_ratio"],               f_stripe if use_stripe else f_ratio)
        ws_tr.write(row, 3,  tr_row["working_capital"],           f_stripe if use_stripe else f_number)
        ws_tr.write(row, 4,  tr_row["debt_to_equity"],            f_stripe if use_stripe else f_ratio)
        ws_tr.write(row, 5,  tr_row["debt_to_assets"],            f_stripe if use_stripe else f_ratio)
        ws_tr.write(row, 6,  tr_row["gross_margin_pct"],          f_stripe if use_stripe else f_pct)
        ws_tr.write(row, 7,  tr_row["operating_margin_pct"],      f_stripe if use_stripe else f_pct)
        ws_tr.write(row, 8,  tr_row["net_margin_pct"],            f_stripe if use_stripe else f_pct)
        ws_tr.write(row, 9,  tr_row["return_on_equity_pct"],      f_stripe if use_stripe else f_pct)
        ws_tr.write(row, 10, tr_row["days_sales_outstanding"],    f_stripe if use_stripe else f_ratio)
        ws_tr.write(row, 11, tr_row["days_payable_outstanding"],  f_stripe if use_stripe else f_ratio)
        row += 1

    # ── TAB 6: Recon Summary ──────────────────────────────────────────
    engine = create_engine(f"sqlite:///{DB_PATH}")
    recon = pd.read_sql("SELECT * FROM recon_period_summary ORDER BY period", engine)

    ws_rc = wb.add_worksheet("Recon Summary")
    ws_rc.set_column("A:A", 10)
    ws_rc.set_column("B:K", 16)
    ws_rc.hide_gridlines(2)

    row = 0
    ws_rc.write(row, 0, COMPANY["name"], f_title); row += 1
    ws_rc.write(row, 0, "Bank Reconciliation – Period Summary", f_subtitle); row += 2

    recon_headers = ["Period","Matched","Unmatched GL","Unmatched Bank",
                     "GL Match %","Bank Match %","Avg Confidence","Weak Matches",
                     "Unmatched GL $","Unmatched Bank $","Net Outstanding"]
    for c, h in enumerate(recon_headers):
        ws_rc.write(row, c, h, f_header)
    row += 1
    ws_rc.freeze_panes(row, 0)
    ws_rc.autofilter(row - 1, 0, row - 1 + len(recon), len(recon_headers) - 1)

    for i, (_, rc) in enumerate(recon.iterrows()):
        use_stripe = i % 2 == 0
        bg = fmt(bg_color=LIGHT_GREY) if use_stripe else fmt()
        nf = f_stripe if use_stripe else f_number
        pf = f_stripe if use_stripe else f_pct
        ws_rc.write(row, 0,  rc["period"],              bg)
        ws_rc.write(row, 1,  rc["matched_count"],       bg)
        ws_rc.write(row, 2,  rc["unmatched_gl_count"],  bg)
        ws_rc.write(row, 3,  rc["unmatched_bank_count"],bg)
        ws_rc.write(row, 4,  rc["match_rate_gl_pct"],   pf)
        ws_rc.write(row, 5,  rc["match_rate_bank_pct"], pf)
        ws_rc.write(row, 6,  rc.get("avg_confidence"),  bg)
        ws_rc.write(row, 7,  rc.get("weak_matches", 0), bg)
        ws_rc.write(row, 8,  rc.get("unmatched_gl_value", 0),   nf)
        ws_rc.write(row, 9,  rc.get("unmatched_bank_value", 0), nf)
        ws_rc.write(row, 10, rc.get("net_outstanding", 0),      nf)
        row += 1

    wb.close()
    return out_path

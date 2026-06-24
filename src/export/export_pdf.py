"""
export_pdf.py
=============
Phase 5 — PDF export (boardroom-ready report)

Generates a professional, multi-page PDF using ReportLab Platypus with:
  Page 1  — Cover page (company, period, auditor, reporting standard)
  Page 2  — Executive Summary (KPIs, headline ratios, key highlights)
  Page 3  — Income Statement (full GAAP format with YoY column)
  Page 4  — Balance Sheet (classified, full with YoY)
  Page 5  — Statement of Cash Flows (indirect method)
  Page 6  — Financial Ratios & KPIs
  Page 7  — Bank Reconciliation Summary

All negative values are shown in parentheses (GAAP convention).
Page headers and footers include company name, period, and page number.
"""

import sys
from pathlib import Path
from datetime import datetime

import pandas as pd
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm, mm
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_RIGHT, TA_LEFT
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    PageBreak, HRFlowable, KeepTogether
)
from reportlab.platypus.flowables import HRFlowable
from sqlalchemy import create_engine

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from config.pipeline_config import DB_PATH, REPORTS, SIMULATION, COMPANY
from src.statements.income_statement import build_income_statement_with_yoy
from src.statements.balance_sheet import build_balance_sheet_with_yoy
from src.statements.cash_flow import build_cash_flow_statement_with_yoy
from src.statements.ratios import compute_ratios_with_yoy


# ── Palette ────────────────────────────────────────────────────────────
NAVY  = colors.HexColor("#1B3A6B")
TEAL  = colors.HexColor("#0E7C7B")
LIGHT = colors.HexColor("#EAF2FF")
MID   = colors.HexColor("#D0E4FF")
GREY  = colors.HexColor("#F5F5F5")
RED   = colors.HexColor("#C0392B")
WHITE = colors.white
BLACK = colors.black


def _fmt(val, decimals=0):
    """GAAP-style number: negative in parentheses, thousands separator."""
    if val is None:
        return "—"
    val = round(val, decimals) + 0.0
    if abs(val) < 10 ** (-decimals) / 2:
        return "—"
    if val < 0:
        return f"({abs(val):,.{decimals}f})"
    return f"{val:,.{decimals}f}"


def _pct(val, decimals=1):
    if val is None:
        return "—"
    sign = "+" if val > 0 else ""
    return f"{sign}{val:.{decimals}f}%"


class _PageTemplate:
    """Canvas-level header/footer drawn on every page."""
    def __init__(self, company, period, report_std):
        self.company    = company
        self.period     = period
        self.report_std = report_std

    def __call__(self, canvas, doc):
        canvas.saveState()
        w, h = A4
        # Header bar
        canvas.setFillColor(NAVY)
        canvas.rect(0, h - 1.6*cm, w, 1.6*cm, fill=True, stroke=False)
        canvas.setFillColor(WHITE)
        canvas.setFont("Helvetica-Bold", 9)
        canvas.drawString(1.5*cm, h - 1.0*cm, self.company)
        canvas.setFont("Helvetica", 8)
        canvas.drawRightString(w - 1.5*cm, h - 1.0*cm,
                               f"Period: {self.period}  |  {self.report_std}")
        # Footer
        canvas.setFillColor(NAVY)
        canvas.rect(0, 0, w, 0.9*cm, fill=True, stroke=False)
        canvas.setFillColor(WHITE)
        canvas.setFont("Helvetica", 7.5)
        canvas.drawString(1.5*cm, 0.3*cm, "CONFIDENTIAL — For internal use only")
        canvas.drawRightString(w - 1.5*cm, 0.3*cm, f"Page {doc.page}")
        canvas.restoreState()


def _styles():
    base = getSampleStyleSheet()
    def S(name, **kw):
        return ParagraphStyle(name, parent=base["Normal"], **kw)

    return {
        "h1":       S("h1", fontSize=26, fontName="Helvetica-Bold",
                       textColor=NAVY, spaceAfter=6, leading=32),
        "h2":       S("h2", fontSize=14, fontName="Helvetica-Bold",
                       textColor=NAVY, spaceBefore=14, spaceAfter=4),
        "h3":       S("h3", fontSize=11, fontName="Helvetica-Bold",
                       textColor=TEAL, spaceBefore=10, spaceAfter=3),
        "body":     S("body", fontSize=9, leading=13, spaceAfter=4),
        "small":    S("small", fontSize=7.5, textColor=colors.grey, leading=11),
        "cover_sub":S("cover_sub", fontSize=13, textColor=colors.grey, spaceAfter=4),
        "cover_meta":S("cover_meta",fontSize=10, textColor=TEAL, spaceAfter=2, fontName="Helvetica-Bold"),
        "cell_r":   S("cell_r", fontSize=8, alignment=TA_RIGHT, fontName="Helvetica"),
        "cell_l":   S("cell_l", fontSize=8, alignment=TA_LEFT,  fontName="Helvetica"),
        "cell_hdr": S("cell_hdr", fontSize=8, alignment=TA_CENTER, fontName="Helvetica-Bold",
                       textColor=WHITE),
    }


def _table_style(col_widths=None):
    """Base table style for all financial tables."""
    return TableStyle([
        # Header row
        ("BACKGROUND",   (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR",    (0, 0), (-1, 0), WHITE),
        ("FONTNAME",     (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE",     (0, 0), (-1, 0), 8),
        ("ALIGN",        (1, 0), (-1, 0), "RIGHT"),
        ("ALIGN",        (0, 0), (0, 0),  "LEFT"),
        ("BOTTOMPADDING",(0, 0), (-1, 0), 5),
        ("TOPPADDING",   (0, 0), (-1, 0), 5),
        # Data rows
        ("FONTNAME",     (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE",     (0, 1), (-1, -1), 8),
        ("ROWBACKGROUNDS",(0, 1), (-1, -1), [WHITE, GREY]),
        ("ALIGN",        (1, 1), (-1, -1), "RIGHT"),
        ("ALIGN",        (0, 1), (0, -1),  "LEFT"),
        ("GRID",         (0, 0), (-1, -1), 0.3, colors.HexColor("#C8D8E8")),
        ("TOPPADDING",   (0, 1), (-1, -1), 3),
        ("BOTTOMPADDING",(0, 1), (-1, -1), 3),
        ("LEFTPADDING",  (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ])


def _statement_table(lines, period, prior_period, styles, col1_width=10*cm):
    """
    Convert a statement's `lines` list into a ReportLab Table.
    Returns (table_object, table_style).
    """
    W = A4[0] - 4*cm  # usable width
    col_w = [col1_width, (W - col1_width) / 3, (W - col1_width) / 3, (W - col1_width) / 3]

    data = [[
        Paragraph("Line Item",         styles["cell_hdr"]),
        Paragraph(period,              styles["cell_hdr"]),
        Paragraph(prior_period or "—", styles["cell_hdr"]),
        Paragraph("YoY Δ%",            styles["cell_hdr"]),
    ]]
    ts_cmds = list(_table_style().getCommands())

    for i, line in enumerate(lines):
        row_idx = len(data)
        label   = line["label"].strip()
        val     = line["value"]
        is_sec  = val is None
        is_sub  = line["is_subtotal"]

        if is_sec:
            data.append([
                Paragraph(label, ParagraphStyle("sh", fontSize=8, fontName="Helvetica-Bold",
                                                 textColor=WHITE)),
                "", "", ""
            ])
            ts_cmds += [
                ("BACKGROUND",   (0, row_idx), (-1, row_idx), TEAL),
                ("SPAN",         (0, row_idx), (-1, row_idx)),
                ("TOPPADDING",   (0, row_idx), (-1, row_idx), 4),
                ("BOTTOMPADDING",(0, row_idx), (-1, row_idx), 4),
            ]
            continue

        indent = "    " * line["indent"]
        val_str = _fmt(val)
        fn = "Helvetica-Bold" if is_sub else "Helvetica"
        data.append([
            Paragraph(indent + label, ParagraphStyle("lbl", fontSize=8, fontName=fn)),
            Paragraph(val_str,        ParagraphStyle("num", fontSize=8, fontName=fn, alignment=TA_RIGHT)),
            Paragraph("—",            ParagraphStyle("num", fontSize=8, fontName=fn, alignment=TA_RIGHT)),
            Paragraph("—",            ParagraphStyle("num", fontSize=8, fontName=fn, alignment=TA_RIGHT)),
        ])

        if is_sub:
            ts_cmds += [
                ("FONTNAME",   (0, row_idx), (-1, row_idx), "Helvetica-Bold"),
                ("LINEABOVE",  (0, row_idx), (-1, row_idx), 1.0, NAVY),
                ("BACKGROUND", (0, row_idx), (-1, row_idx), LIGHT),
            ]

    t = Table(data, colWidths=col_w, repeatRows=1)
    t.setStyle(TableStyle(ts_cmds))
    return t


def build_pdf(tb: pd.DataFrame, ob: pd.DataFrame, period: str, out_path: Path):
    """Build the boardroom PDF and write to `out_path`. Returns out_path."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    S = _styles()

    is_stmt = build_income_statement_with_yoy(tb, period)
    bs_stmt = build_balance_sheet_with_yoy(tb, ob, period)
    cf_stmt = build_cash_flow_statement_with_yoy(tb, ob, period)
    ratios  = compute_ratios_with_yoy(tb, ob, period)

    yoy_is = is_stmt.get("yoy")
    yoy_bs = bs_stmt.get("yoy")
    yoy_cf = cf_stmt.get("yoy")
    yoy_r  = ratios.get("yoy")
    prior  = yoy_is["prior_period"] if yoy_is else "N/A"

    engine = create_engine(f"sqlite:///{DB_PATH}")
    recon  = pd.read_sql("SELECT * FROM recon_period_summary ORDER BY period", engine)

    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=A4,
        leftMargin=2*cm, rightMargin=2*cm,
        topMargin=2.4*cm, bottomMargin=1.8*cm,
        title=f"{COMPANY['name']} Financial Report — {period}",
        author=COMPANY["name"],
    )

    page_cb = _PageTemplate(COMPANY["name"], period, COMPANY["reporting_standard"])
    story   = []

    # ── COVER PAGE ─────────────────────────────────────────────────────
    story.append(Spacer(1, 4*cm))
    story.append(Paragraph(COMPANY["name"], S["h1"]))
    story.append(HRFlowable(width="100%", thickness=3, color=TEAL, spaceAfter=14))
    story.append(Paragraph("Financial Report", S["cover_sub"]))
    story.append(Spacer(1, 1*cm))

    for label, value in [
        ("Reporting Period", period),
        ("Standard",         COMPANY["reporting_standard"]),
        ("Currency",         COMPANY["currency"]),
        ("Auditor",          COMPANY["auditor"]),
        ("Fiscal Year End",  COMPANY["fiscal_year_end"]),
        ("Generated",        datetime.now().strftime("%Y-%m-%d %H:%M")),
    ]:
        story.append(Paragraph(f"<b>{label}:</b>  {value}", S["body"]))

    story.append(Spacer(1, 2*cm))
    story.append(Paragraph(
        "This report contains confidential financial information prepared for "
        "internal use by authorised personnel only.",
        ParagraphStyle("disc", fontSize=8, textColor=colors.grey, leading=11)
    ))
    story.append(PageBreak())

    # ── EXECUTIVE SUMMARY ──────────────────────────────────────────────
    story.append(Paragraph("Executive Summary", S["h2"]))
    story.append(HRFlowable(width="100%", thickness=1, color=TEAL, spaceAfter=8))

    m   = is_stmt["margins"]
    h   = ratios["headline"]
    kpi_data = [
        ["Metric", period, prior, "YoY"],
        ["Net Income",          _fmt(is_stmt["net_income"]),
                                _fmt(yoy_is["net_income"]["prior"] if yoy_is else None),
                                _pct(yoy_is["net_income"]["delta_pct"] if yoy_is else None)],
        ["Total Revenue",       _fmt(is_stmt["total_revenue"]),
                                _fmt(yoy_is["total_revenue"]["prior"] if yoy_is else None),
                                _pct(yoy_is["total_revenue"]["delta_pct"] if yoy_is else None)],
        ["Gross Profit",        _fmt(is_stmt["gross_profit"]),
                                _fmt(yoy_is["gross_profit"]["prior"] if yoy_is else None),
                                _pct(yoy_is["gross_profit"]["delta_pct"] if yoy_is else None)],
        ["Total Assets",        _fmt(bs_stmt["total_assets"]),
                                _fmt(yoy_bs["total_assets"]["prior"] if yoy_bs else None),
                                _pct(yoy_bs["total_assets"]["delta_pct"] if yoy_bs else None)],
        ["Total Equity",        _fmt(bs_stmt["total_equity"]),
                                _fmt(yoy_bs["total_equity"]["prior"] if yoy_bs else None),
                                _pct(yoy_bs["total_equity"]["delta_pct"] if yoy_bs else None)],
        ["Current Ratio",       f"{h['current_ratio']:.2f}x", "—", "—"],
        ["Debt-to-Equity",      f"{h['debt_to_equity']:.2f}x", "—", "—"],
        ["Operating Margin",    f"{h['operating_margin_pct']:.1f}%", "—", "—"],
        ["Net Margin",          f"{m['net_margin_pct']:.1f}%", "—", "—"],
        ["Cash Flow from Ops",  _fmt(cf_stmt["cfo"]),
                                _fmt(yoy_cf["cfo"]["prior"] if yoy_cf else None),
                                _pct(yoy_cf["cfo"]["delta_pct"] if yoy_cf else None)],
    ]

    W = A4[0] - 4*cm
    t = Table(kpi_data, colWidths=[W*0.40, W*0.20, W*0.20, W*0.20])
    ts = _table_style()
    t.setStyle(ts)
    story.append(t)
    story.append(PageBreak())

    # ── INCOME STATEMENT ───────────────────────────────────────────────
    story.append(Paragraph("Income Statement", S["h2"]))
    story.append(HRFlowable(width="100%", thickness=1, color=TEAL, spaceAfter=8))
    story.append(_statement_table(is_stmt["lines"], period, prior, S, col1_width=10*cm))
    story.append(Spacer(1, 0.5*cm))
    story.append(Paragraph(
        f"Gross Margin: <b>{m['gross_margin_pct']:.1f}%</b>  |  "
        f"Operating Margin: <b>{m['operating_margin_pct']:.1f}%</b>  |  "
        f"Net Margin: <b>{m['net_margin_pct']:.1f}%</b>", S["small"]
    ))
    story.append(PageBreak())

    # ── BALANCE SHEET ──────────────────────────────────────────────────
    story.append(Paragraph("Balance Sheet", S["h2"]))
    story.append(HRFlowable(width="100%", thickness=1, color=TEAL, spaceAfter=8))
    prior_bs_p = yoy_bs["prior_period"] if yoy_bs else "—"
    story.append(_statement_table(bs_stmt["lines"], period, prior_bs_p, S, col1_width=10.5*cm))
    story.append(Spacer(1, 0.3*cm))
    balanced_str = "✓ Balanced" if bs_stmt["is_balanced"] else "✗ Out of Balance"
    story.append(Paragraph(f"Balance check: <b>{balanced_str}</b>", S["small"]))
    story.append(PageBreak())

    # ── CASH FLOW ──────────────────────────────────────────────────────
    story.append(Paragraph("Statement of Cash Flows (Indirect Method)", S["h2"]))
    story.append(HRFlowable(width="100%", thickness=1, color=TEAL, spaceAfter=8))
    prior_cf_p = yoy_cf["prior_period"] if yoy_cf else "—"
    story.append(_statement_table(cf_stmt["lines"], period, prior_cf_p, S, col1_width=11*cm))
    story.append(Spacer(1, 0.3*cm))
    tie_str = "✓ Ties to Balance Sheet" if cf_stmt["ties_to_balance_sheet"] else "✗ Does not tie"
    story.append(Paragraph(f"Cash flow check: <b>{tie_str}</b>", S["small"]))
    story.append(PageBreak())

    # ── RATIOS ─────────────────────────────────────────────────────────
    story.append(Paragraph("Financial Ratios & KPIs", S["h2"]))
    story.append(HRFlowable(width="100%", thickness=1, color=TEAL, spaceAfter=8))

    r   = ratios
    pr  = compute_ratios_with_yoy(tb, ob, yoy_r["prior_period"]) if yoy_r else None

    def rv(cat, key): return r[cat].get(key)
    def pv(cat, key): return pr[cat].get(key) if pr else None

    ratio_data = [
        ["Ratio", period, yoy_r["prior_period"] if yoy_r else "Prior", "Δ"],
        ["— LIQUIDITY —", "", "", ""],
        ["Current Ratio",             f"{rv('liquidity','current_ratio'):.2f}x",
                                      f"{pv('liquidity','current_ratio'):.2f}x" if pv('liquidity','current_ratio') else "—",
                                      _pct(yoy_r["current_ratio"]["delta_pct"] if yoy_r and "current_ratio" in yoy_r else None, 1)],
        ["Quick Ratio",               f"{rv('liquidity','quick_ratio'):.2f}x", "—", "—"],
        ["Working Capital",           _fmt(rv('liquidity','working_capital')), "—", "—"],
        ["— LEVERAGE —", "", "", ""],
        ["Debt-to-Equity",            f"{rv('leverage','debt_to_equity'):.2f}x",
                                      f"{pv('leverage','debt_to_equity'):.2f}x" if pv('leverage','debt_to_equity') else "—", "—"],
        ["Debt-to-Assets",            f"{rv('leverage','debt_to_assets'):.2f}x", "—", "—"],
        ["— PROFITABILITY —", "", "", ""],
        ["Gross Margin %",            f"{rv('profitability','gross_margin_pct'):.1f}%", "—", "—"],
        ["Operating Margin %",        f"{rv('profitability','operating_margin_pct'):.1f}%",
                                      f"{pv('profitability','operating_margin_pct'):.1f}%" if pv('profitability','operating_margin_pct') else "—",
                                      _pct(yoy_r["operating_margin_pct"]["delta_pct"] if yoy_r and "operating_margin_pct" in yoy_r else None, 1)],
        ["Net Margin %",              f"{rv('profitability','net_margin_pct'):.1f}%", "—", "—"],
        ["Return on Equity %",        f"{rv('profitability','return_on_equity_pct'):.1f}%" if rv('profitability','return_on_equity_pct') else "—", "—", "—"],
        ["— EFFICIENCY —", "", "", ""],
        ["Days Sales Outstanding",    f"{rv('efficiency','days_sales_outstanding'):.1f} days", "—", "—"],
        ["Days Payable Outstanding",  f"{rv('efficiency','days_payable_outstanding'):.1f} days", "—", "—"],
    ]

    rt = Table(ratio_data, colWidths=[W*0.45, W*0.18, W*0.18, W*0.19])
    rts = _table_style()
    # Section-header rows within the ratio table
    rts_cmds = list(rts.getCommands())
    for i, row_data in enumerate(ratio_data[1:], start=1):
        if str(row_data[0]).startswith("—"):
            rts_cmds += [
                ("BACKGROUND",  (0, i), (-1, i), TEAL),
                ("TEXTCOLOR",   (0, i), (-1, i), WHITE),
                ("FONTNAME",    (0, i), (-1, i), "Helvetica-Bold"),
                ("FONTSIZE",    (0, i), (-1, i), 8),
            ]
    rt.setStyle(TableStyle(rts_cmds))
    story.append(rt)
    story.append(PageBreak())

    # ── RECON SUMMARY ──────────────────────────────────────────────────
    story.append(Paragraph("Bank Reconciliation Summary", S["h2"]))
    story.append(HRFlowable(width="100%", thickness=1, color=TEAL, spaceAfter=8))

    recon_data = [["Period","Matched","Unmatched GL","Unmatched Bank","GL Match %","Net Outstanding"]]
    for _, rc in recon.iterrows():
        recon_data.append([
            rc["period"],
            str(int(rc["matched_count"])),
            str(int(rc["unmatched_gl_count"])),
            str(int(rc["unmatched_bank_count"])),
            f"{rc['match_rate_gl_pct']:.1f}%",
            _fmt(rc.get("net_outstanding", 0)),
        ])

    rcols = [W*0.14, W*0.12, W*0.16, W*0.16, W*0.14, W*0.18]
    rt2 = Table(recon_data, colWidths=rcols, repeatRows=1)
    rt2.setStyle(_table_style())
    story.append(rt2)

    doc.build(story, onFirstPage=page_cb, onLaterPages=page_cb)
    return out_path

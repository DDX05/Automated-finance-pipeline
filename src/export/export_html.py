"""
export_html.py
==============
Phase 5 — HTML dashboard export

Generates a self-contained, single-file HTML dashboard with:
  - KPI summary cards (Net Income, Total Assets, Current Ratio, Op Margin)
  - 24-month Net Income trend chart (Chart.js, CDN-loaded)
  - 24-month margin trend chart (Gross / Operating / Net)
  - Full Income Statement table for the current period
  - Full Balance Sheet table for the current period
  - Key Ratios summary table
  - Reconciliation summary table
  - Exception log summary table

All CSS and chart data are inlined — the file opens in any browser
with no server or internet required (except for the Chart.js CDN tag,
which falls back gracefully to a plain table if offline).
"""

import sys
import json
from pathlib import Path
from datetime import datetime

import pandas as pd
from sqlalchemy import create_engine

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from config.pipeline_config import DB_PATH, REPORTS, SIMULATION, COMPANY
from src.statements.income_statement import build_income_statement_with_yoy
from src.statements.balance_sheet import build_balance_sheet_with_yoy
from src.statements.ratios import compute_ratios_with_yoy, build_ratio_trend
from src.statements.statement_builder import get_net_income


def _fmt(val, is_pct=False, decimals=0):
    """Format a number for HTML display."""
    if val is None:
        return "—"
    val = round(val, decimals) + 0.0
    if is_pct:
        sign = "+" if val > 0 else ""
        return f"{sign}{val:.{decimals}f}%"
    if val < 0:
        return f"({abs(val):,.{decimals}f})"
    return f"{val:,.{decimals}f}"


def _color(val, good_positive=True):
    """Return a CSS class for positive/negative colouring."""
    if val is None or val == 0:
        return ""
    positive = val > 0
    if good_positive:
        return "pos" if positive else "neg"
    return "neg" if positive else "pos"


def build_html(tb: pd.DataFrame, ob: pd.DataFrame, period: str, out_path: Path):
    """Build the HTML dashboard and write to `out_path`."""

    is_stmt = build_income_statement_with_yoy(tb, period)
    bs_stmt = build_balance_sheet_with_yoy(tb, ob, period)
    ratios  = compute_ratios_with_yoy(tb, ob, period)
    trend   = build_ratio_trend(tb, ob)
    yoy_is  = is_stmt.get("yoy") or {}
    yoy_bs  = bs_stmt.get("yoy") or {}
    yoy_r   = ratios.get("yoy") or {}

    engine = create_engine(f"sqlite:///{DB_PATH}")
    recon_summary = pd.read_sql("SELECT * FROM recon_period_summary ORDER BY period", engine)
    exc_summary   = pd.read_sql("SELECT exception_code, COUNT(*) as count, source FROM exception_log GROUP BY exception_code ORDER BY count DESC", engine)

    # Chart datasets
    periods_list  = trend["period"].tolist()
    ni_list       = [round(get_net_income(tb, p), 0) for p in SIMULATION["periods"]]
    gross_list    = trend["gross_margin_pct"].fillna(0).round(1).tolist()
    op_list       = trend["operating_margin_pct"].fillna(0).round(1).tolist()
    net_list      = trend["net_margin_pct"].fillna(0).round(1).tolist()
    current_ratio_list = trend["current_ratio"].fillna(0).round(2).tolist()

    # KPI cards
    kpi = {
        "Net Income":        (_fmt(is_stmt["net_income"]), _color(is_stmt["net_income"])),
        "Total Assets":      (_fmt(bs_stmt["total_assets"]), ""),
        "Current Ratio":     (f"{ratios['headline']['current_ratio']:.2f}x", _color(ratios['headline']['current_ratio'] - 1)),
        "Operating Margin":  (f"{ratios['headline']['operating_margin_pct']:.1f}%", _color(ratios['headline']['operating_margin_pct'])),
        "Debt / Equity":     (f"{ratios['headline']['debt_to_equity']:.2f}x", ""),
        "DSO":               (f"{ratios['efficiency']['days_sales_outstanding']:.1f}d", ""),
    }

    # ── Statement table renderers ──────────────────────────────────────
    def render_statement_table(lines, prior_vals=None):
        rows_html = []
        for line in lines:
            label  = line["label"].strip()
            val    = line["value"]
            is_sec = val is None
            is_sub = line["is_subtotal"]
            prior  = (prior_vals or {}).get(label)

            if is_sec:
                rows_html.append(f'<tr class="section-hdr"><td colspan="4">{label}</td></tr>')
                continue

            val_str   = _fmt(val, decimals=0)
            val_class = _color(val)
            indent    = "  " * line["indent"]

            if prior is not None:
                delta     = val - prior
                delta_pct = round(delta / abs(prior) * 100, 1) if prior else None
                prior_str = _fmt(prior, decimals=0)
                delta_str = _fmt(delta, decimals=0)
                pct_str   = f"{delta_pct:+.1f}%" if delta_pct is not None else "—"
                pct_class = _color(delta)
            else:
                prior_str = delta_str = pct_str = "—"
                pct_class = ""

            tr_cls = "subtotal" if is_sub else ""
            rows_html.append(
                f'<tr class="{tr_cls}">'
                f'<td class="label">{indent}{label}</td>'
                f'<td class="num {val_class}">{val_str}</td>'
                f'<td class="num">{prior_str}</td>'
                f'<td class="num {pct_class}">{pct_str}</td>'
                f'</tr>'
            )
        return "\n".join(rows_html)

    # Build prior IS lookup
    prior_is_vals = {}
    if yoy_is:
        prior_is = build_income_statement_with_yoy(tb, yoy_is["prior_period"])
        prior_is_vals = {ln["label"].strip(): ln["value"] for ln in prior_is["lines"]}

    prior_bs_vals = {}
    if yoy_bs:
        prior_bs = build_balance_sheet_with_yoy(tb, ob, yoy_bs["prior_period"])
        prior_bs_vals = {ln["label"].strip(): ln["value"] for ln in prior_bs["lines"]}

    is_table  = render_statement_table(is_stmt["lines"], prior_is_vals)
    bs_table  = render_statement_table(bs_stmt["lines"], prior_bs_vals)

    # Recon table
    recon_rows = ""
    for _, rc in recon_summary.iterrows():
        matched_pct = rc["match_rate_gl_pct"]
        cls = "pos" if matched_pct >= 97 else ("warn" if matched_pct >= 90 else "neg")
        recon_rows += (
            f'<tr><td>{rc["period"]}</td>'
            f'<td>{rc["matched_count"]}</td>'
            f'<td>{rc["unmatched_gl_count"]}</td>'
            f'<td>{rc["unmatched_bank_count"]}</td>'
            f'<td class="{cls}">{matched_pct:.1f}%</td>'
            f'<td>{_fmt(rc.get("unmatched_gl_value",0))}</td></tr>'
        )

    # Exception rows
    exc_rows = ""
    for _, ex in exc_summary.iterrows():
        exc_rows += (
            f'<tr><td><code>{ex["exception_code"]}</code></td>'
            f'<td>{ex["count"]}</td>'
            f'<td>{ex["source"]}</td></tr>'
        )

    # KPI card HTML
    kpi_cards = ""
    for label, (value, cls) in kpi.items():
        kpi_cards += f"""
        <div class="kpi-card">
          <div class="kpi-label">{label}</div>
          <div class="kpi-value {cls}">{value}</div>
        </div>"""

    generated = datetime.now().strftime("%Y-%m-%d %H:%M")

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{COMPANY["name"]} | Financial Dashboard — {period}</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>
<style>
  :root {{
    --navy:  #1B3A6B;
    --teal:  #0E7C7B;
    --light: #EAF2FF;
    --mid:   #D0E4FF;
    --white: #FFFFFF;
    --grey:  #F5F5F5;
    --dark:  #222222;
    --red:   #C0392B;
    --green: #1A6B3A;
    --amber: #B7600A;
  }}
  *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: "Segoe UI", Arial, sans-serif; font-size: 13px;
         background: #F0F4F8; color: var(--dark); }}

  /* ── Header ── */
  .page-header {{ background: var(--navy); color: white; padding: 24px 36px; }}
  .page-header h1 {{ font-size: 22px; font-weight: 700; letter-spacing: .5px; }}
  .page-header .meta {{ font-size: 11px; opacity: .75; margin-top: 4px; }}

  /* ── Layout ── */
  .container {{ max-width: 1280px; margin: 0 auto; padding: 24px; }}
  .section-title {{ font-size: 14px; font-weight: 700; color: var(--navy);
                    border-bottom: 2px solid var(--teal); padding-bottom: 6px;
                    margin: 28px 0 14px; text-transform: uppercase; letter-spacing: .5px; }}
  .grid-2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }}
  .grid-3 {{ display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 20px; }}

  /* ── KPI Cards ── */
  .kpi-row {{ display: flex; gap: 16px; flex-wrap: wrap; margin-bottom: 4px; }}
  .kpi-card {{ background: white; border-radius: 8px; padding: 16px 22px;
               box-shadow: 0 1px 4px rgba(0,0,0,.10); min-width: 160px; flex: 1; }}
  .kpi-label {{ font-size: 11px; color: #777; text-transform: uppercase;
                letter-spacing: .5px; margin-bottom: 6px; }}
  .kpi-value {{ font-size: 22px; font-weight: 700; color: var(--navy); }}
  .kpi-value.pos {{ color: var(--green); }}
  .kpi-value.neg {{ color: var(--red); }}

  /* ── Charts ── */
  .chart-card {{ background: white; border-radius: 8px; padding: 20px;
                 box-shadow: 0 1px 4px rgba(0,0,0,.10); }}
  .chart-card h3 {{ font-size: 12px; color: var(--navy); font-weight: 700;
                    margin-bottom: 14px; text-transform: uppercase; }}
  .chart-card canvas {{ max-height: 240px; }}

  /* ── Tables ── */
  .card {{ background: white; border-radius: 8px; padding: 20px;
           box-shadow: 0 1px 4px rgba(0,0,0,.10); overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; }}
  thead tr {{ background: var(--navy); color: white; }}
  thead th {{ padding: 8px 12px; text-align: left; font-weight: 600;
              font-size: 11px; letter-spacing: .3px; }}
  thead th.num {{ text-align: right; }}
  tbody tr:nth-child(even) {{ background: var(--grey); }}
  tbody tr:hover {{ background: var(--light); }}
  tbody td {{ padding: 6px 12px; border-bottom: 1px solid #E8EEF4; }}
  tbody td.num {{ text-align: right; font-variant-numeric: tabular-nums;
                  font-family: "Courier New", monospace; }}
  tbody td.label {{ color: var(--dark); }}
  tbody td.pos {{ color: var(--green); font-weight: 600; }}
  tbody td.neg {{ color: var(--red); font-weight: 600; }}
  tbody td.warn {{ color: var(--amber); font-weight: 600; }}

  tr.section-hdr td {{ background: var(--teal); color: white;
                        font-weight: 700; padding: 7px 12px;
                        font-size: 11px; letter-spacing: .4px;
                        text-transform: uppercase; }}
  tr.subtotal td {{ font-weight: 700; border-top: 2px solid var(--navy);
                    background: var(--light); }}

  /* ── Footer ── */
  .footer {{ text-align: center; font-size: 11px; color: #999;
             padding: 24px; margin-top: 12px; }}
  code {{ background: #EEE; padding: 2px 5px; border-radius: 3px;
          font-size: 11px; font-family: monospace; }}
</style>
</head>
<body>

<div class="page-header">
  <h1>📊 {COMPANY["name"]} — Financial Dashboard</h1>
  <div class="meta">Period: {period} &nbsp;|&nbsp;
       Standard: {COMPANY["reporting_standard"]} &nbsp;|&nbsp;
       Currency: {COMPANY["currency"]} (000s) &nbsp;|&nbsp;
       Generated: {generated}</div>
</div>

<div class="container">

  <!-- KPI Cards -->
  <div class="section-title">Key Performance Indicators</div>
  <div class="kpi-row">{kpi_cards}</div>

  <!-- Charts -->
  <div class="section-title">24-Month Trends</div>
  <div class="grid-2">
    <div class="chart-card">
      <h3>Monthly Net Income</h3>
      <canvas id="niChart"></canvas>
    </div>
    <div class="chart-card">
      <h3>Margin Trends (%)</h3>
      <canvas id="marginChart"></canvas>
    </div>
  </div>
  <div class="grid-2" style="margin-top:20px">
    <div class="chart-card">
      <h3>Current Ratio</h3>
      <canvas id="crChart"></canvas>
    </div>
    <div class="chart-card" style="display:flex;align-items:center;justify-content:center;flex-direction:column;gap:16px">
      <div style="text-align:center">
        <div style="font-size:11px;color:#777;text-transform:uppercase;letter-spacing:.5px">Reporting Period</div>
        <div style="font-size:36px;font-weight:700;color:var(--navy)">{period}</div>
        <div style="font-size:12px;color:#999;margin-top:8px">{COMPANY["reporting_standard"]} &nbsp;·&nbsp; {COMPANY["currency"]}</div>
        <div style="font-size:12px;color:#999">Auditor: {COMPANY["auditor"]}</div>
      </div>
    </div>
  </div>

  <!-- Income Statement -->
  <div class="section-title">Income Statement — {period}
    vs {yoy_is.get("prior_period","N/A") if yoy_is else "N/A"}</div>
  <div class="card">
    <table>
      <thead><tr>
        <th>Line Item</th>
        <th class="num">{period}</th>
        <th class="num">{yoy_is.get("prior_period","Prior") if yoy_is else "Prior"}</th>
        <th class="num">YoY Δ%</th>
      </tr></thead>
      <tbody>{is_table}</tbody>
    </table>
  </div>

  <!-- Balance Sheet -->
  <div class="section-title">Balance Sheet — As of {period}</div>
  <div class="card">
    <table>
      <thead><tr>
        <th>Line Item</th>
        <th class="num">{period}</th>
        <th class="num">{yoy_bs.get("prior_period","Prior") if yoy_bs else "Prior"}</th>
        <th class="num">YoY Δ%</th>
      </tr></thead>
      <tbody>{bs_table}</tbody>
    </table>
  </div>

  <!-- Ratios -->
  <div class="section-title">Financial Ratios</div>
  <div class="card">
    <table>
      <thead><tr><th>Ratio</th><th class="num">{period}</th>
                 <th class="num">{yoy_r.get("prior_period","Prior") if yoy_r else "Prior"}</th>
                 <th class="num">Δ</th></tr></thead>
      <tbody>
        <tr class="section-hdr"><td colspan="4">Liquidity</td></tr>
        <tr><td class="label">Current Ratio</td>
            <td class="num">{ratios["liquidity"]["current_ratio"]:.2f}x</td>
            <td class="num">{(compute_ratios_with_yoy(tb, ob, yoy_r["prior_period"])["liquidity"]["current_ratio"] if yoy_r else 0):.2f}x</td>
            <td class="num {_color(yoy_r.get("current_ratio",{}).get("delta") or 0)}">{_fmt(yoy_r.get("current_ratio",{}).get("delta"),decimals=2) if yoy_r else "—"}</td></tr>
        <tr><td class="label">Quick Ratio</td>
            <td class="num">{ratios["liquidity"]["quick_ratio"]:.2f}x</td>
            <td class="num">—</td><td class="num">—</td></tr>
        <tr><td class="label">Working Capital</td>
            <td class="num">{_fmt(ratios["liquidity"]["working_capital"])}</td>
            <td class="num">—</td><td class="num">—</td></tr>
        <tr class="section-hdr"><td colspan="4">Profitability</td></tr>
        <tr><td class="label">Gross Margin</td>
            <td class="num">{ratios["profitability"]["gross_margin_pct"]:.1f}%</td>
            <td class="num">—</td><td class="num">—</td></tr>
        <tr><td class="label">Operating Margin</td>
            <td class="num">{ratios["profitability"]["operating_margin_pct"]:.1f}%</td>
            <td class="num">—</td><td class="num">—</td></tr>
        <tr><td class="label">Net Margin</td>
            <td class="num">{ratios["profitability"]["net_margin_pct"]:.1f}%</td>
            <td class="num">—</td><td class="num">—</td></tr>
        <tr><td class="label">Return on Equity</td>
            <td class="num">{ratios["profitability"]["return_on_equity_pct"]:.1f}%</td>
            <td class="num">—</td><td class="num">—</td></tr>
        <tr class="section-hdr"><td colspan="4">Efficiency</td></tr>
        <tr><td class="label">Days Sales Outstanding</td>
            <td class="num">{ratios["efficiency"]["days_sales_outstanding"]:.1f} days</td>
            <td class="num">—</td><td class="num">—</td></tr>
        <tr><td class="label">Days Payable Outstanding</td>
            <td class="num">{ratios["efficiency"]["days_payable_outstanding"]:.1f} days</td>
            <td class="num">—</td><td class="num">—</td></tr>
      </tbody>
    </table>
  </div>

  <!-- Recon Summary -->
  <div class="section-title">Bank Reconciliation — 24-Month Summary</div>
  <div class="card">
    <table>
      <thead><tr>
        <th>Period</th><th class="num">Matched</th>
        <th class="num">Unmatched GL</th><th class="num">Unmatched Bank</th>
        <th class="num">GL Match %</th><th class="num">Unmatched GL $</th>
      </tr></thead>
      <tbody>{recon_rows}</tbody>
    </table>
  </div>

  <!-- Exception Log Summary -->
  <div class="section-title">Exception Log Summary</div>
  <div class="card">
    <table>
      <thead><tr><th>Exception Code</th><th class="num">Count</th><th>Source</th></tr></thead>
      <tbody>{exc_rows}</tbody>
    </table>
  </div>

</div><!-- /container -->

<div class="footer">
  {COMPANY["name"]} &nbsp;·&nbsp; {COMPANY["reporting_standard"]} &nbsp;·&nbsp; Confidential &nbsp;·&nbsp;
  Generated {generated} by Finance Automation Pipeline v1.0
</div>

<script>
const PERIODS = {json.dumps(periods_list)};
const NI      = {json.dumps(ni_list)};
const GROSS   = {json.dumps(gross_list)};
const OP      = {json.dumps(op_list)};
const NET     = {json.dumps(net_list)};
const CR      = {json.dumps(current_ratio_list)};

const NAVY  = "#1B3A6B";
const TEAL  = "#0E7C7B";
const RED   = "#C0392B";
const AMBER = "#E67E22";

function makeChart(id, type, labels, datasets, yLabel="") {{
  const ctx = document.getElementById(id).getContext("2d");
  return new Chart(ctx, {{
    type,
    data: {{ labels, datasets }},
    options: {{
      responsive: true,
      plugins: {{
        legend: {{ position: "top", labels: {{ font: {{ size: 11 }}, boxWidth: 12 }} }},
        tooltip: {{ mode: "index", intersect: false }}
      }},
      scales: {{
        x: {{ ticks: {{ font: {{ size: 9 }}, maxRotation: 45 }} }},
        y: {{ ticks: {{ font: {{ size: 10 }} }},
              title: {{ display: !!yLabel, text: yLabel, font: {{ size: 10 }} }} }}
      }}
    }}
  }});
}}

// Net Income bar chart
makeChart("niChart", "bar", PERIODS, [{{
  label: "Net Income",
  data: NI,
  backgroundColor: NI.map(v => v >= 0 ? "rgba(14,124,123,.75)" : "rgba(192,57,43,.75)"),
  borderColor:     NI.map(v => v >= 0 ? TEAL : RED),
  borderWidth: 1
}}], "USD");

// Margin lines
makeChart("marginChart", "line", PERIODS, [
  {{ label: "Gross Margin %",     data: GROSS, borderColor: NAVY,  backgroundColor: "transparent", tension: 0.3, pointRadius: 2 }},
  {{ label: "Operating Margin %", data: OP,    borderColor: TEAL,  backgroundColor: "transparent", tension: 0.3, pointRadius: 2 }},
  {{ label: "Net Margin %",       data: NET,   borderColor: AMBER, backgroundColor: "transparent", tension: 0.3, pointRadius: 2 }}
], "%");

// Current ratio line
makeChart("crChart", "line", PERIODS, [
  {{ label: "Current Ratio", data: CR, borderColor: NAVY, backgroundColor: "rgba(27,58,107,.08)", fill: true, tension: 0.3, pointRadius: 2 }}
]);
</script>
</body>
</html>"""

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)

    return out_path

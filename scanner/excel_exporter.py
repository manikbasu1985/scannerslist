"""
Styled Excel (.xlsx) Workbook Exporter using openpyxl.
Supports:
  1. Momentum Scan
  2. RSI Momentum Scanner
  3. Bullish Momentum Pivot Scanner
"""

from __future__ import annotations

import io
from datetime import datetime
from typing import Dict

import pandas as pd
from openpyxl import Workbook
from openpyxl.formatting.rule import ColorScaleRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


HEADER_FILL = PatternFill(start_color="0F4C5C", end_color="0F4C5C", fill_type="solid")
ZEBRA_FILL = PatternFill(start_color="F7FAFC", end_color="F7FAFC", fill_type="solid")
HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
TITLE_FONT = Font(name="Calibri", size=14, bold=True, color="0F4C5C")
BODY_FONT = Font(name="Calibri", size=10, color="1F2937")
BOLD_FONT = Font(name="Calibri", size=10, bold=True, color="111827")

THIN_BORDER = Border(
    left=Side(style="thin", color="D1D5DB"),
    right=Side(style="thin", color="D1D5DB"),
    top=Side(style="thin", color="D1D5DB"),
    bottom=Side(style="thin", color="D1D5DB"),
)


def _auto_fit_columns(ws, max_width: int = 44):
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = 0
        for cell in col:
            val = str(cell.value or "")
            if len(val) > max_len:
                max_len = len(val)
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), max_width)


def build_excel_report(df: pd.DataFrame, filter_meta: Dict, scanner_type: str = "Momentum Scan") -> bytes:
    wb = Workbook()

    # ---- Tab 1: Scan_Results ----
    ws1 = wb.active
    ws1.title = "Scan_Results"
    ws1.views.sheetView[0].showGridLines = True

    ws1["A1"] = f"NSE {scanner_type} — Pure Equity Technical & Fundamental Report"
    ws1["A1"].font = TITLE_FONT
    ws1["A2"] = (
        f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M IST')} | "
        f"Matches: {len(df)} | Source: {filter_meta.get('data_mode', 'Upstox API v3')}"
    )
    ws1["A2"].font = Font(name="Calibri", size=10, italic=True, color="4B5563")

    if scanner_type == "RSI Momentum Scanner":
        cols_tab1 = [
            ("Symbol", "Symbol", "@"),
            ("Sector", "sector", "@"),
            ("Mkt Cap (₹ Cr)", "market_cap_cr", "#,##0.0"),
            ("Price (INR)", "price", "#,##0.00"),
            ("Monthly RSI(14)", "monthly_rsi", "0.00"),
            ("Weekly RSI(14)", "weekly_rsi", "0.00"),
            ("Daily RSI(14)", "daily_rsi", "0.00"),
            ("Prev Day RSI(14)", "prev_day_rsi", "0.00"),
            ("Vol×Price (M INR)", "vol_price_m", "#,##0.00"),
            ("1M Return (%)", "ret_1m_pct", "0.00"),
            ("P/E", "pe_ratio", "0.00"),
            ("ROE (%)", "roe_pct", "0.00"),
            ("Rev Growth (%)", "revenue_growth_pct", "0.00"),
            ("EPS Growth (%)", "earnings_growth_pct", "0.00"),
            ("Fund. Score", "fundamental_score", "0"),
            ("Grade", "fundamental_grade", "@"),
        ]
        score_col_idx = 15
    elif scanner_type == "Bullish Momentum Pivot Scanner":
        cols_tab1 = [
            ("Symbol", "Symbol", "@"),
            ("Sector", "sector", "@"),
            ("Price (INR)", "price", "#,##0.00"),
            ("Setup Stage", "setup_stage", "@"),
            ("Crossover / Retest Signal", "crossover_signal", "@"),
            ("Prev M-Pivot", "prev_monthly_pivot", "#,##0.00"),
            ("Curr M-Pivot", "monthly_pivot", "#,##0.00"),
            ("Monthly R1", "monthly_r1", "#,##0.00"),
            ("Weekly Pivot", "weekly_pivot", "#,##0.00"),
            ("Weekly R1", "weekly_r1", "#,##0.00"),
            ("Weekly R2", "weekly_r2", "#,##0.00"),
            ("Mkt Cap (₹ Cr)", "market_cap_cr", "#,##0.0"),
            ("ROE (%)", "roe_pct", "0.00"),
            ("Fund. Score", "fundamental_score", "0"),
            ("Grade", "fundamental_grade", "@"),
            ("Entry Suggestion", "entry_suggestion", "@"),
        ]
        score_col_idx = 14
    else:
        cols_tab1 = [
            ("Symbol", "Symbol", "@"),
            ("Sector", "sector", "@"),
            ("Price (INR)", "price", "#,##0.00"),
            ("SMA", "sma", "#,##0.00"),
            ("% Above SMA", "pct_above_sma", "0.00"),
            ("All-Time High", "ath", "#,##0.00"),
            ("ATH Above Price (%)", "ath_above_price_pct", "0.00"),
            ("Price×Vol 1M (M INR)", "price_vol_1m_m", "#,##0.00"),
            ("Mkt Cap (M INR)", "market_cap_m", "#,##0.0"),
            ("Mkt Cap (₹ Cr)", "market_cap_cr", "#,##0.0"),
            ("1M Return (%)", "ret_1m_pct", "0.00"),
            ("P/E", "pe_ratio", "0.00"),
            ("ROE (%)", "roe_pct", "0.00"),
            ("Rev Growth (%)", "revenue_growth_pct", "0.00"),
            ("EPS Growth (%)", "earnings_growth_pct", "0.00"),
            ("Fund. Score", "fundamental_score", "0"),
            ("Grade", "fundamental_grade", "@"),
        ]
        score_col_idx = 16

    header_row = 4
    for c_idx, (label, _, _) in enumerate(cols_tab1, start=1):
        cell = ws1.cell(row=header_row, column=c_idx, value=label)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN_BORDER
    ws1.row_dimensions[header_row].height = 26

    for r_idx, (_, row) in enumerate(df.iterrows(), start=header_row + 1):
        for c_idx, (_, key, num_fmt) in enumerate(cols_tab1, start=1):
            val = row.get(key)
            if pd.isna(val):
                val = None
            cell = ws1.cell(row=r_idx, column=c_idx, value=val)
            cell.font = BOLD_FONT if c_idx == 1 else BODY_FONT
            cell.border = THIN_BORDER
            if r_idx % 2 == 1:
                cell.fill = ZEBRA_FILL
            if num_fmt != "@":
                cell.number_format = num_fmt
                cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=(key == "entry_suggestion"))

    if len(df) > 0:
        score_col = get_column_letter(score_col_idx)
        ws1.conditional_formatting.add(
            f"{score_col}{header_row + 1}:{score_col}{header_row + len(df)}",
            ColorScaleRule(
                start_type="num", start_value=0, start_color="F87171",
                mid_type="num", mid_value=50, mid_color="FBBF24",
                end_type="num", end_value=100, end_color="34D399",
            ),
        )

    ws1.freeze_panes = f"B{header_row + 1}"
    ws1.auto_filter.ref = f"A{header_row}:{get_column_letter(len(cols_tab1))}{header_row + len(df)}"
    _auto_fit_columns(ws1)

    # ---- Tab 2: Fundamental_Insights ----
    ws2 = wb.create_sheet(title="Fundamental_Insights")
    ws2["A1"] = "Fundamental Drivers — Why These Stocks Are Performing Well"
    ws2["A1"].font = TITLE_FONT

    cols_tab2 = [
        ("Symbol", "Symbol"),
        ("Company", "Company"),
        ("Sector", "sector"),
        ("Industry", "industry"),
        ("Mkt Cap (₹ Cr)", "market_cap_cr"),
        ("Fund. Score", "fundamental_score"),
        ("Grade", "fundamental_grade"),
        ("Operating Margin (%)", "operating_margin_pct"),
        ("Debt / Equity (x)", "debt_to_equity"),
        ("Forward P/E", "forward_pe"),
        ("Why It's Performing Well", "why_performing_well"),
    ]

    for c_idx, (label, _) in enumerate(cols_tab2, start=1):
        cell = ws2.cell(row=3, column=c_idx, value=label)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = THIN_BORDER
    ws2.row_dimensions[3].height = 24

    for r_idx, (_, row) in enumerate(df.iterrows(), start=4):
        for c_idx, (_, key) in enumerate(cols_tab2, start=1):
            val = row.get(key)
            if pd.isna(val):
                val = None
            cell = ws2.cell(row=r_idx, column=c_idx, value=val)
            cell.font = BOLD_FONT if c_idx == 1 else BODY_FONT
            cell.border = THIN_BORDER
            if r_idx % 2 == 1:
                cell.fill = ZEBRA_FILL
            cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=(c_idx == len(cols_tab2)))

    ws2.freeze_panes = "B4"
    _auto_fit_columns(ws2, max_width=65)

    # ---- Tab 3: Filter_Settings ----
    ws3 = wb.create_sheet(title="Filter_Settings")
    ws3["A1"] = f"{scanner_type} — Configuration Snapshot"
    ws3["A1"].font = TITLE_FONT

    ws3.cell(row=3, column=1, value="Parameter").font = HEADER_FONT
    ws3.cell(row=3, column=1).fill = HEADER_FILL
    ws3.cell(row=3, column=2, value="Value").font = HEADER_FONT
    ws3.cell(row=3, column=2).fill = HEADER_FILL

    for idx, (k, v) in enumerate(filter_meta.items(), start=4):
        c1 = ws3.cell(row=idx, column=1, value=str(k))
        c2 = ws3.cell(row=idx, column=2, value=str(v))
        c1.font = BOLD_FONT
        c2.font = BODY_FONT
        c1.border = THIN_BORDER
        c2.border = THIN_BORDER

    _auto_fit_columns(ws3, max_width=55)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()

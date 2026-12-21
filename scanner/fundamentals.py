"""
Fundamental Enrichment & "Why It's Performing Well" Engine.

Upstox API provides real-time quotes and historical OHLCV candles, but does not
provide fundamental financial ratios or market capitalization. This module enriches
shortlisted NSE stocks via Yahoo Finance (.NS suffix) and synthesizes a plain-English
fundamental performance thesis and Fundamental Strength Score (0-100).
"""

from __future__ import annotations

from typing import Dict, List, Optional
import yfinance as yf


def _safe_float(val, scale: float = 1.0) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val) * scale
        if f != f:  # NaN check
            return None
        return round(f, 2)
    except (TypeError, ValueError):
        return None


def analyze_fundamental_drivers(metrics: Dict) -> Dict:
    """
    Score fundamental quality (0-100) and generate concise, factual reasons
    explaining why the stock is performing well.
    """
    score = 0
    reasons: List[str] = []

    rev_g = metrics.get("revenue_growth_pct")
    earn_g = metrics.get("earnings_growth_pct")
    roe = metrics.get("roe_pct")
    op_margin = metrics.get("operating_margin_pct")
    de_ratio = metrics.get("debt_to_equity")
    pe = metrics.get("pe_ratio")
    fwd_pe = metrics.get("forward_pe")
    inst_hold = metrics.get("inst_holding_pct")

    # 1. Revenue Growth (max 20 pts)
    if rev_g is not None:
        if rev_g >= 20:
            score += 20
            reasons.append(f"Strong top-line expansion (Rev +{rev_g:.1f}% YoY)")
        elif rev_g >= 10:
            score += 14
            reasons.append(f"Healthy revenue growth (+{rev_g:.1f}% YoY)")
        elif rev_g > 0:
            score += 7

    # 2. Earnings / Profit Growth (max 25 pts)
    if earn_g is not None:
        if earn_g >= 25:
            score += 25
            reasons.append(f"Rapid earnings acceleration (EPS +{earn_g:.1f}% YoY)")
        elif earn_g >= 12:
            score += 17
            reasons.append(f"Solid profit growth (+{earn_g:.1f}% YoY)")
        elif earn_g > 0:
            score += 8

    # 3. Return on Equity (max 20 pts)
    if roe is not None:
        if roe >= 20:
            score += 20
            reasons.append(f"Superior capital efficiency (ROE {roe:.1f}%)")
        elif roe >= 15:
            score += 14
            reasons.append(f"Strong ROE ({roe:.1f}%)")
        elif roe >= 10:
            score += 8

    # 4. Operating Margin (max 15 pts)
    if op_margin is not None:
        if op_margin >= 20:
            score += 15
            reasons.append(f"High operating margin ({op_margin:.1f}%)")
        elif op_margin >= 12:
            score += 10
            reasons.append(f"Healthy margins ({op_margin:.1f}%)")
        elif op_margin > 0:
            score += 5

    # 5. Balance Sheet Safety - Debt/Equity (max 10 pts)
    if de_ratio is not None:
        # yfinance often returns D/E as percentage (e.g. 45 means 0.45x)
        de_x = de_ratio / 100.0 if de_ratio > 10 else de_ratio
        if de_x <= 0.3:
            score += 10
            reasons.append(f"Near debt-free balance sheet (D/E {de_x:.2f}x)")
        elif de_x <= 0.8:
            score += 6
            reasons.append(f"Manageable leverage (D/E {de_x:.2f}x)")

    # 6. Valuation & Institutional Backing (max 10 pts)
    if pe is not None and fwd_pe is not None and 0 < fwd_pe < pe:
        score += 5
        reasons.append(f"Forward P/E ({fwd_pe:.1f}) improving vs TTM ({pe:.1f})")
    if inst_hold is not None and inst_hold >= 15:
        score += 5
        reasons.append(f"Institutional backing ({inst_hold:.1f}% held)")

    if not reasons:
        reasons.append("Technical momentum near ATH (limited fundamental data reported)")

    if score >= 75:
        grade = "A (High Conviction)"
    elif score >= 55:
        grade = "B (Strong)"
    elif score >= 35:
        grade = "C (Moderate)"
    else:
        grade = "D (Technical-Led)"

    return {
        "fundamental_score": min(100, score),
        "fundamental_grade": grade,
        "why_performing_well": " • ".join(reasons[:4]),
    }


def fetch_fundamentals_yf(symbol: str) -> Dict:
    """Fetch Market Cap and key fundamental metrics for an NSE ticker via yfinance."""
    ticker_str = f"{symbol.strip().upper()}.NS"
    try:
        info = yf.Ticker(ticker_str).info or {}
    except Exception:
        info = {}

    mkt_cap_inr = _safe_float(info.get("marketCap"), scale=1.0)
    mkt_cap_m = round(mkt_cap_inr / 1e6, 2) if mkt_cap_inr else None
    mkt_cap_cr = round(mkt_cap_inr / 1e7, 2) if mkt_cap_inr else None

    raw_de = _safe_float(info.get("debtToEquity"), scale=1.0)
    de_ratio_x = round(raw_de / 100.0, 2) if (raw_de is not None and raw_de > 10) else raw_de

    metrics = {
        "sector": info.get("sector") or "N/A",
        "industry": info.get("industry") or "N/A",
        "market_cap_inr": mkt_cap_inr,
        "market_cap_m": mkt_cap_m,      # Million INR (matches TradingView '50 M INR')
        "market_cap_cr": mkt_cap_cr,    # Crore INR (Indian convention)
        "pe_ratio": _safe_float(info.get("trailingPE")),
        "forward_pe": _safe_float(info.get("forwardPE")),
        "pb_ratio": _safe_float(info.get("priceToBook")),
        "roe_pct": _safe_float(info.get("returnOnEquity"), scale=100.0),
        "revenue_growth_pct": _safe_float(info.get("revenueGrowth"), scale=100.0),
        "earnings_growth_pct": _safe_float(info.get("earningsGrowth"), scale=100.0),
        "operating_margin_pct": _safe_float(info.get("operatingMargins"), scale=100.0),
        "debt_to_equity": de_ratio_x,
        "dividend_yield_pct": _safe_float(info.get("dividendYield"), scale=100.0),
        "inst_holding_pct": _safe_float(info.get("heldPercentInstitutions"), scale=100.0),
    }

    analysis = analyze_fundamental_drivers(metrics)
    metrics.update(analysis)
    return metrics

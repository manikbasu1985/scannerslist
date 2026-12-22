"""
Upstox API v3 Client for Pure-Equity NSE Scanning.

Supports 3 Scanners:
  1. Momentum Scan                  (ATH Proximity + SMA 50 + PV 1M)
  2. RSI Momentum Scanner           (Multi-TF Wilder's RSI 14)
  3. Bullish Momentum Pivot Scanner (Monthly & Weekly Floor Pivots: P, R1, R2 + Crossover & Retest)
"""

from __future__ import annotations

import gzip
import json
import re
import time
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote

import numpy as np
import pandas as pd
import requests


NSE_INSTRUMENTS_URL = (
    "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
)
UPSTOX_V3_BASE = "https://api.upstox.com/v3"

_NON_EQUITY_NAME_RE = re.compile(
    r"\b("
    r"ETF|EXCHANGE\s+TRADED|MUTUAL\s+FUND|INDEX\s+FUND|LIQUID\s+FUND|"
    r"GOLD\s+FUND|SILVER\s+FUND|GILT|BOND|BONDS|DEBENTURE|NCD|"
    r"SOVEREIGN\s+GOLD|SGB|TREASURY|T-BILL|G-SEC|REIT|INVIT|"
    r"INFRASTRUCTURE\s+TRUST|INVESTMENT\s+TRUST|REAL\s+ESTATE\s+INVESTMENT|"
    r"NIFTY\s+50|NIFTY\s+BANK|NIFTY\s+NEXT|NIFTY\s+IT|SENSEX|"
    r"BEES|AMC\s+ETF|FMP|CLOSE\s+ENDED"
    r")\b",
    re.IGNORECASE,
)

_NON_EQUITY_SYMBOL_RE = re.compile(
    r"(BEES$|ETF$|IETF$|LIQUID$|GILT$|^SGB|NCD$|REIT$|INVIT$|-RE$|-GS$|-BL$)",
    re.IGNORECASE,
)

_NON_EQUITY_ISIN_TYPES = {"04", "07", "08", "14"}


def is_pure_equity(symbol: str, name: str = "", isin: str = "", quote_type: str = "") -> bool:
    """Return True only if the instrument is a regular corporate equity share."""
    sym = (symbol or "").strip().upper()
    nm = (name or "").strip()
    code = (isin or "").strip().upper()
    qtype = (quote_type or "").strip().upper()

    if not sym:
        return False
    if qtype and qtype != "EQUITY":
        return False
    if code:
        if not code.startswith("INE"):
            return False
        if len(code) >= 10 and code[8:10] in _NON_EQUITY_ISIN_TYPES:
            return False
    if _NON_EQUITY_SYMBOL_RE.search(sym):
        return False
    if nm and _NON_EQUITY_NAME_RE.search(nm):
        return False
    return True


def compute_wilder_rsi(close_series: pd.Series, period: int = 14) -> pd.Series:
    """Compute Wilder's RSI (exact match to TradingView's ta.rsi(close, 14))."""
    closes = pd.to_numeric(close_series, errors="coerce").dropna()
    if len(closes) < period + 1:
        return pd.Series(dtype=float)

    delta = closes.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)

    avg_gain = gain.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()

    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    rsi = rsi.where(avg_loss != 0.0, 100.0)
    return rsi


def compute_floor_pivots(high: float, low: float, close: float) -> Dict[str, float]:
    """
    Standard Floor Pivot Points:
      P  = (H + L + C) / 3
      R1 = (2 * P) - L
      R2 = P + (H - L)
      S1 = (2 * P) - H
      S2 = P - (H - L)
    """
    p = (high + low + close) / 3.0
    r1 = (2.0 * p) - low
    r2 = p + (high - low)
    s1 = (2.0 * p) - high
    s2 = p - (high - low)
    return {
        "P": round(p, 2),
        "R1": round(r1, 2),
        "R2": round(r2, 2),
        "S1": round(s1, 2),
        "S2": round(s2, 2),
    }


def _drop_incomplete_period(df: pd.DataFrame, period_type: str, ref_date: Optional[date] = None) -> pd.DataFrame:
    """
    Drop the latest candle if it belongs to the currently ongoing month or ISO week,
    ensuring Pivot Points are always calculated from completed prior periods.
    """
    if df.empty or len(df) < 2:
        return df
    today = ref_date or date.today()
    last_ts = pd.Timestamp(df["timestamp"].iloc[-1])
    last_d = last_ts.date()

    if period_type == "month":
        if last_d.year == today.year and last_d.month == today.month:
            return df.iloc[:-1].reset_index(drop=True)
    elif period_type == "week":
        if last_d.isocalendar()[:2] == today.isocalendar()[:2]:
            return df.iloc[:-1].reset_index(drop=True)
    return df


def analyze_pivot_signals(
    daily_df: pd.DataFrame,
    weekly_df: pd.DataFrame,
    monthly_df: pd.DataFrame,
    live_ltp: Optional[float] = None,
    retest_tolerance_pct: float = 1.5,
) -> Optional[Dict]:
    """
    Compute Monthly & Weekly Floor Pivots, detect crossovers above Monthly R1 / Weekly R1 / Weekly R2,
    and generate concrete Entry / Retest suggestions.
    """
    if daily_df.empty or len(daily_df) < 5:
        return None

    completed_m = _drop_incomplete_period(monthly_df, "month")
    completed_w = _drop_incomplete_period(weekly_df, "week")

    if len(completed_m) < 2 or len(completed_w) < 1:
        return None

    # Current Monthly Pivot uses last completed month; Previous Monthly Pivot uses month before that
    curr_m_src = completed_m.iloc[-1]
    prev_m_src = completed_m.iloc[-2]
    curr_w_src = completed_w.iloc[-1]

    m_piv = compute_floor_pivots(float(curr_m_src["high"]), float(curr_m_src["low"]), float(curr_m_src["close"]))
    prev_m_piv = compute_floor_pivots(float(prev_m_src["high"]), float(prev_m_src["low"]), float(prev_m_src["close"]))
    w_piv = compute_floor_pivots(float(curr_w_src["high"]), float(curr_w_src["low"]), float(curr_w_src["close"]))

    last_d = daily_df.iloc[-1]
    prev_d = daily_df.iloc[-2]
    price = live_ltp if (live_ltp and live_ltp > 0) else float(last_d["close"])
    prev_close = float(prev_d["close"])
    today_low = float(last_d["low"])

    # Crossover checks: Price > Level AND Previous Close <= Level
    cross_m_r1 = (price > m_piv["R1"]) and (prev_close <= m_piv["R1"])
    cross_w_r1 = (price > w_piv["R1"]) and (prev_close <= w_piv["R1"])
    cross_w_r2 = (price > w_piv["R2"]) and (prev_close <= w_piv["R2"])

    triggered_levels: List[str] = []
    if cross_m_r1:
        triggered_levels.append(f"Monthly R1 (₹{m_piv['R1']:,.2f})")
    if cross_w_r1:
        triggered_levels.append(f"Weekly R1 (₹{w_piv['R1']:,.2f})")
    if cross_w_r2:
        triggered_levels.append(f"Weekly R2 (₹{w_piv['R2']:,.2f})")

    # Check if stock already broke above R1/R2 in last 5 days and is now retesting & bouncing
    retest_levels: List[str] = []
    recent_5 = daily_df.tail(5)
    for label, lvl in [("Monthly R1", m_piv["R1"]), ("Weekly R1", w_piv["R1"]), ("Weekly R2", w_piv["R2"])]:
        # Broke above in prior 4 days, dipped within tolerance of level today, and closed/trading above it
        prior_above = (recent_5["close"].iloc[:-1] > lvl).any()
        touched_zone = today_low <= lvl * (1.0 + retest_tolerance_pct / 100.0)
        bounced_up = price > lvl and price > float(last_d["open"])
        if prior_above and touched_zone and bounced_up:
            retest_levels.append(f"{label} (₹{lvl:,.2f})")

    # Build Entry Suggestion
    if retest_levels:
        setup_stage = "Retest Bounce Active"
        entry_suggestion = (
            f"Retest & bounce active at {', '.join(retest_levels)}. "
            f"Watch continuation above ₹{float(last_d['high']):,.2f}; invalidation below pivot zone."
        )
    elif triggered_levels:
        setup_stage = "Fresh Breakout Crossover"
        entry_suggestion = (
            f"Crossed {', '.join(triggered_levels)}. "
            f"Wait for pullback/retest toward breakout level and bullish move up for optimal R:R entry."
        )
    else:
        setup_stage = "Above Pivots (Monitoring)"
        entry_suggestion = (
            f"Trading above M-Pivot (₹{m_piv['P']:,.2f}) & W-Pivot (₹{w_piv['P']:,.2f}). "
            f"Watch breakout above M-R1 (₹{m_piv['R1']:,.2f}) or W-R1 (₹{w_piv['R1']:,.2f})."
        )

    if len(daily_df) >= 22:
        p_1m = float(daily_df.iloc[-22]["close"])
        ret_1m_pct = ((price - p_1m) / p_1m) * 100.0 if p_1m > 0 else 0.0
    else:
        ret_1m_pct = 0.0

    return {
        "price": round(price, 2),
        "prev_close": round(prev_close, 2),
        "monthly_pivot": m_piv["P"],
        "prev_monthly_pivot": prev_m_piv["P"],
        "monthly_r1": m_piv["R1"],
        "monthly_r2": m_piv["R2"],
        "weekly_pivot": w_piv["P"],
        "weekly_r1": w_piv["R1"],
        "weekly_r2": w_piv["R2"],
        "cross_m_r1": cross_m_r1,
        "cross_w_r1": cross_w_r1,
        "cross_w_r2": cross_w_r2,
        "any_r_crossover": (cross_m_r1 or cross_w_r1 or cross_w_r2),
        "has_retest_bounce": bool(retest_levels),
        "crossover_signal": " + ".join(triggered_levels) if triggered_levels else ("Retest: " + " + ".join(retest_levels) if retest_levels else "None"),
        "setup_stage": setup_stage,
        "entry_suggestion": entry_suggestion,
        "ret_1m_pct": round(ret_1m_pct, 2),
    }


class UpstoxClient:
    """Lightweight, rate-limit-aware Upstox v3 REST client."""

    def __init__(self, access_token: str, timeout: int = 20):
        self.access_token = access_token.strip()
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/json",
                "Authorization": f"Bearer {self.access_token}",
            }
        )

    @staticmethod
    def fetch_nse_equity_master() -> pd.DataFrame:
        resp = requests.get(NSE_INSTRUMENTS_URL, timeout=30)
        resp.raise_for_status()
        raw_bytes = gzip.decompress(resp.content)
        records = json.loads(raw_bytes.decode("utf-8"))

        eq_rows = []
        for item in records:
            if item.get("segment") != "NSE_EQ" or item.get("instrument_type") != "EQ":
                continue
            sym = (item.get("trading_symbol") or "").strip().upper()
            nm = (item.get("name") or "").strip()
            isin = (item.get("isin") or "").strip().upper()
            if not is_pure_equity(sym, nm, isin):
                continue
            eq_rows.append(
                {
                    "symbol": sym,
                    "name": nm,
                    "instrument_key": (item.get("instrument_key") or "").strip(),
                    "isin": isin,
                    "exchange_token": str(item.get("exchange_token", "")),
                }
            )

        df = pd.DataFrame(eq_rows).drop_duplicates(subset=["symbol"]).reset_index(drop=True)
        return df

    def validate_token(self) -> Tuple[bool, str]:
        if not self.access_token:
            return False, "Access token is empty."
        url = f"{UPSTOX_V3_BASE}/market-quote/ltp"
        try:
            r = self.session.get(url, params={"instrument_key": "NSE_EQ|INE002A01018"}, timeout=self.timeout)
            if r.status_code == 200:
                return True, "Token verified."
            if r.status_code == 401:
                return False, "Token expired or invalid. Generate a fresh daily token."
            return False, f"Verification failed (HTTP {r.status_code})."
        except requests.RequestException:
            return False, "Unable to reach Upstox API. Check network connectivity."

    def get_ltp_quotes(self, instrument_keys: List[str], batch_size: int = 200) -> Dict[str, Dict]:
        results: Dict[str, Dict] = {}
        url = f"{UPSTOX_V3_BASE}/market-quote/ltp"
        for i in range(0, len(instrument_keys), batch_size):
            batch = instrument_keys[i : i + batch_size]
            resp = self.session.get(url, params={"instrument_key": ",".join(batch)}, timeout=self.timeout)
            if resp.status_code == 429:
                time.sleep(1.0)
                resp = self.session.get(url, params={"instrument_key": ",".join(batch)}, timeout=self.timeout)
            resp.raise_for_status()
            payload = resp.json().get("data", {})
            for _, quote_obj in payload.items():
                token_key = quote_obj.get("instrument_token")
                if token_key:
                    results[token_key] = {
                        "ltp": float(quote_obj.get("last_price") or 0.0),
                        "volume": float(quote_obj.get("volume") or 0.0),
                        "prev_close": float(quote_obj.get("cp") or 0.0),
                    }
            time.sleep(0.05)
        return results

    def get_historical_candles(
        self, instrument_key: str, unit: str, interval: int, from_date: str, to_date: str
    ) -> pd.DataFrame:
        encoded_key = quote(instrument_key, safe="")
        url = f"{UPSTOX_V3_BASE}/historical-candle/{encoded_key}/{unit}/{interval}/{to_date}/{from_date}"
        resp = self.session.get(url, timeout=self.timeout)
        if resp.status_code == 429:
            time.sleep(1.2)
            resp = self.session.get(url, timeout=self.timeout)
        if resp.status_code != 200:
            return pd.DataFrame()
        candles = resp.json().get("data", {}).get("candles", [])
        if not candles:
            return pd.DataFrame()
        df = pd.DataFrame(candles, columns=["timestamp", "open", "high", "low", "close", "volume", "oi"])
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        return df.sort_values("timestamp").reset_index(drop=True)

    # ---------- SCANNER 1: MOMENTUM SCAN ----------
    def get_stock_technicals(self, instrument_key: str, sma_period: int = 50, live_ltp: Optional[float] = None) -> Optional[Dict]:
        today = date.today()
        to_str = today.isoformat()
        daily_from = (today - timedelta(days=max(140, sma_period * 3))).isoformat()

        daily_df = self.get_historical_candles(instrument_key, "days", 1, daily_from, to_str)
        if daily_df.empty or len(daily_df) < sma_period:
            return None
        monthly_df = self.get_historical_candles(instrument_key, "months", 1, "2000-01-01", to_str)
        if monthly_df.empty:
            return None

        last_daily = daily_df.iloc[-1]
        price = live_ltp if (live_ltp and live_ltp > 0) else float(last_daily["close"])
        sma_val = float(daily_df["close"].tail(sma_period).mean())
        ath = float(max(monthly_df["high"].max(), daily_df["high"].max(), price))

        if len(monthly_df) >= 2:
            price_vol_1m = max(
                float(monthly_df.iloc[-1]["close"] * monthly_df.iloc[-1]["volume"]),
                float(monthly_df.iloc[-2]["close"] * monthly_df.iloc[-2]["volume"]),
            )
        else:
            price_vol_1m = float(monthly_df.iloc[-1]["close"] * monthly_df.iloc[-1]["volume"])

        ath_above_price_pct = ((ath - price) / price) * 100.0 if price > 0 else 999.0
        pct_below_ath = ((ath - price) / ath) * 100.0 if ath > 0 else 999.0
        pct_above_sma = ((price - sma_val) / sma_val) * 100.0 if sma_val > 0 else 0.0
        ret_1m_pct = (
            ((price - float(daily_df.iloc[-22]["close"])) / float(daily_df.iloc[-22]["close"])) * 100.0
            if len(daily_df) >= 22 and float(daily_df.iloc[-22]["close"]) > 0
            else 0.0
        )

        return {
            "price": round(price, 2),
            "sma": round(sma_val, 2),
            "pct_above_sma": round(pct_above_sma, 2),
            "ath": round(ath, 2),
            "ath_above_price_pct": round(ath_above_price_pct, 2),
            "pct_below_ath": round(pct_below_ath, 2),
            "price_vol_1m_inr": round(price_vol_1m, 2),
            "price_vol_1m_m": round(price_vol_1m / 1e6, 2),
            "ret_1m_pct": round(ret_1m_pct, 2),
        }

    # ---------- SCANNER 2: RSI MOMENTUM SCANNER ----------
    def get_rsi_momentum_technicals(
        self, instrument_key: str, rsi_period: int = 14, live_ltp: Optional[float] = None, live_volume: Optional[float] = None
    ) -> Optional[Dict]:
        today = date.today()
        to_str = today.isoformat()
        daily_df = self.get_historical_candles(instrument_key, "days", 1, (today - timedelta(days=180)).isoformat(), to_str)
        if daily_df.empty or len(daily_df) < rsi_period + 5:
            return None
        d_rsi = compute_wilder_rsi(daily_df["close"], period=rsi_period)
        if len(d_rsi) < 2:
            return None

        weekly_df = self.get_historical_candles(instrument_key, "weeks", 1, (today - timedelta(days=365 * 3)).isoformat(), to_str)
        if weekly_df.empty or len(weekly_df) < rsi_period + 2:
            return None
        w_rsi = compute_wilder_rsi(weekly_df["close"], period=rsi_period)

        monthly_df = self.get_historical_candles(instrument_key, "months", 1, (today - timedelta(days=365 * 10)).isoformat(), to_str)
        if monthly_df.empty or len(monthly_df) < rsi_period + 2:
            return None
        m_rsi = compute_wilder_rsi(monthly_df["close"], period=rsi_period)
        if w_rsi.empty or m_rsi.empty:
            return None

        last_daily = daily_df.iloc[-1]
        price = live_ltp if (live_ltp and live_ltp > 0) else float(last_daily["close"])
        vol = live_volume if (live_volume and live_volume > 0) else float(last_daily["volume"])
        vol_price_inr = price * vol
        ret_1m_pct = (
            ((price - float(daily_df.iloc[-22]["close"])) / float(daily_df.iloc[-22]["close"])) * 100.0
            if len(daily_df) >= 22 and float(daily_df.iloc[-22]["close"]) > 0
            else 0.0
        )

        return {
            "price": round(price, 2),
            "volume": int(vol),
            "vol_price_inr": round(vol_price_inr, 2),
            "vol_price_m": round(vol_price_inr / 1e6, 2),
            "monthly_rsi": round(float(m_rsi.iloc[-1]), 2),
            "weekly_rsi": round(float(w_rsi.iloc[-1]), 2),
            "daily_rsi": round(float(d_rsi.iloc[-1]), 2),
            "prev_day_rsi": round(float(d_rsi.iloc[-2]), 2),
            "ret_1m_pct": round(ret_1m_pct, 2),
        }

    # ---------- SCANNER 3: BULLISH MOMENTUM PIVOT SCANNER ----------
    def get_pivot_technicals(self, instrument_key: str, live_ltp: Optional[float] = None) -> Optional[Dict]:
        today = date.today()
        to_str = today.isoformat()
        daily_df = self.get_historical_candles(instrument_key, "days", 1, (today - timedelta(days=45)).isoformat(), to_str)
        weekly_df = self.get_historical_candles(instrument_key, "weeks", 1, (today - timedelta(days=60)).isoformat(), to_str)
        monthly_df = self.get_historical_candles(instrument_key, "months", 1, (today - timedelta(days=150)).isoformat(), to_str)
        return analyze_pivot_signals(daily_df, weekly_df, monthly_df, live_ltp=live_ltp)

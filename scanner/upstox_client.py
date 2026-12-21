"""
Upstox API v3 Client for Pure-Equity NSE Scanning.

Automatically strips out ETFs, Mutual Funds, Bonds/NCDs, Sovereign Gold Bonds (SGB),
Government Securities (G-Sec/T-Bills), REITs, and InvITs using:
  1. Indian ISIN rules:
       - Must start with 'INE' (excludes 'INF' Mutual Funds/ETFs & 'IN00' G-Secs/SGBs)
       - Excludes debt/debenture/preference/CP ISIN security-type codes (04, 07, 08, 14)
  2. Symbol & Name regex filters for ETFs, BEES, Bonds, Funds, Trusts, REITs, InvITs.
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

# Strict regex patterns to exclude non-equity instruments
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

# In Indian INE ISINs (e.g., INE002A01018), chars [8:10] denote security type:
# 01 = Equity Shares; 04 = Preference; 07/08 = Secured/Unsecured Debentures/Bonds; 14 = CP
_NON_EQUITY_ISIN_TYPES = {"04", "07", "08", "14"}


def is_pure_equity(symbol: str, name: str = "", isin: str = "", quote_type: str = "") -> bool:
    """Return True only if the instrument is a regular corporate equity share."""
    sym = (symbol or "").strip().upper()
    nm = (name or "").strip()
    code = (isin or "").strip().upper()
    qtype = (quote_type or "").strip().upper()

    if not sym:
        return False

    # yfinance quoteType check (when available)
    if qtype and qtype != "EQUITY":
        return False

    # Indian ISIN validation (when available)
    if code:
        if not code.startswith("INE"):
            # Rejects INF* (ETFs / Mutual Funds) and IN00* (Govt Bonds / SGBs / T-Bills)
            return False
        if len(code) >= 10 and code[8:10] in _NON_EQUITY_ISIN_TYPES:
            return False

    # Symbol & Name keyword checks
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
        """
        Download and parse Upstox's NSE BOD instrument master JSON.gz.
        Strictly filters for pure NSE_EQ corporate equities (no ETFs, bonds, MFs, SGBs, REITs).
        """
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
        """Quick token check using a single LTP V3 call on RELIANCE."""
        if not self.access_token:
            return False, "Access token is empty."
        url = f"{UPSTOX_V3_BASE}/market-quote/ltp"
        try:
            r = self.session.get(
                url,
                params={"instrument_key": "NSE_EQ|INE002A01018"},
                timeout=self.timeout,
            )
            if r.status_code == 200:
                return True, "Token verified."
            if r.status_code == 401:
                return False, "Token expired or invalid. Generate a fresh daily token."
            return False, f"Verification failed (HTTP {r.status_code})."
        except requests.RequestException:
            return False, "Unable to reach Upstox API. Check network connectivity."

    def get_ltp_quotes(
        self, instrument_keys: List[str], batch_size: int = 200
    ) -> Dict[str, Dict]:
        """Fetch LTP, volume, and previous close via Upstox V3 LTP Quotes endpoint."""
        results: Dict[str, Dict] = {}
        url = f"{UPSTOX_V3_BASE}/market-quote/ltp"

        for i in range(0, len(instrument_keys), batch_size):
            batch = instrument_keys[i : i + batch_size]
            params = {"instrument_key": ",".join(batch)}
            resp = self.session.get(url, params=params, timeout=self.timeout)
            if resp.status_code == 429:
                time.sleep(1.0)
                resp = self.session.get(url, params=params, timeout=self.timeout)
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
        self,
        instrument_key: str,
        unit: str,
        interval: int,
        from_date: str,
        to_date: str,
    ) -> pd.DataFrame:
        """Fetch historical candles from Upstox V3."""
        encoded_key = quote(instrument_key, safe="")
        url = (
            f"{UPSTOX_V3_BASE}/historical-candle/"
            f"{encoded_key}/{unit}/{interval}/{to_date}/{from_date}"
        )
        resp = self.session.get(url, timeout=self.timeout)
        if resp.status_code == 429:
            time.sleep(1.2)
            resp = self.session.get(url, timeout=self.timeout)
        if resp.status_code != 200:
            return pd.DataFrame()

        candles = resp.json().get("data", {}).get("candles", [])
        if not candles:
            return pd.DataFrame()

        df = pd.DataFrame(
            candles,
            columns=["timestamp", "open", "high", "low", "close", "volume", "oi"],
        )
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        df = df.sort_values("timestamp").reset_index(drop=True)
        return df

    # ---------- SCANNER 1: MOMENTUM SCAN ----------
    def get_stock_technicals(
        self,
        instrument_key: str,
        sma_period: int = 50,
        live_ltp: Optional[float] = None,
    ) -> Optional[Dict]:
        """Compute technicals for Momentum Scan (Daily SMA + Monthly ATH & PV 1M)."""
        today = date.today()
        to_str = today.isoformat()
        daily_from = (today - timedelta(days=max(140, sma_period * 3))).isoformat()

        daily_df = self.get_historical_candles(
            instrument_key, unit="days", interval=1, from_date=daily_from, to_date=to_str
        )
        if daily_df.empty or len(daily_df) < sma_period:
            return None

        monthly_df = self.get_historical_candles(
            instrument_key, unit="months", interval=1, from_date="2000-01-01", to_date=to_str
        )
        if monthly_df.empty:
            return None

        last_daily = daily_df.iloc[-1]
        price = live_ltp if (live_ltp and live_ltp > 0) else float(last_daily["close"])
        sma_val = float(daily_df["close"].tail(sma_period).mean())
        ath = float(max(monthly_df["high"].max(), daily_df["high"].max(), price))

        if len(monthly_df) >= 2:
            curr_m_pv = float(monthly_df.iloc[-1]["close"] * monthly_df.iloc[-1]["volume"])
            prev_m_pv = float(monthly_df.iloc[-2]["close"] * monthly_df.iloc[-2]["volume"])
            price_vol_1m = max(curr_m_pv, prev_m_pv)
        else:
            price_vol_1m = float(monthly_df.iloc[-1]["close"] * monthly_df.iloc[-1]["volume"])

        ath_above_price_pct = ((ath - price) / price) * 100.0 if price > 0 else 999.0
        pct_below_ath = ((ath - price) / ath) * 100.0 if ath > 0 else 999.0
        pct_above_sma = ((price - sma_val) / sma_val) * 100.0 if sma_val > 0 else 0.0

        if len(daily_df) >= 22:
            p_1m_ago = float(daily_df.iloc[-22]["close"])
            ret_1m_pct = ((price - p_1m_ago) / p_1m_ago) * 100.0 if p_1m_ago > 0 else 0.0
        else:
            ret_1m_pct = 0.0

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
        self,
        instrument_key: str,
        rsi_period: int = 14,
        live_ltp: Optional[float] = None,
        live_volume: Optional[float] = None,
    ) -> Optional[Dict]:
        """Compute multi-timeframe Wilder's RSI(14) + Daily Turnover (Volume * Price)."""
        today = date.today()
        to_str = today.isoformat()
        daily_from = (today - timedelta(days=180)).isoformat()
        weekly_from = (today - timedelta(days=365 * 3)).isoformat()
        monthly_from = (today - timedelta(days=365 * 10)).isoformat()

        daily_df = self.get_historical_candles(
            instrument_key, unit="days", interval=1, from_date=daily_from, to_date=to_str
        )
        if daily_df.empty or len(daily_df) < rsi_period + 5:
            return None

        daily_rsi_series = compute_wilder_rsi(daily_df["close"], period=rsi_period)
        if len(daily_rsi_series) < 2:
            return None

        daily_rsi = float(daily_rsi_series.iloc[-1])
        prev_day_rsi = float(daily_rsi_series.iloc[-2])

        weekly_df = self.get_historical_candles(
            instrument_key, unit="weeks", interval=1, from_date=weekly_from, to_date=to_str
        )
        if weekly_df.empty or len(weekly_df) < rsi_period + 2:
            return None
        weekly_rsi_series = compute_wilder_rsi(weekly_df["close"], period=rsi_period)
        if weekly_rsi_series.empty:
            return None
        weekly_rsi = float(weekly_rsi_series.iloc[-1])

        monthly_df = self.get_historical_candles(
            instrument_key, unit="months", interval=1, from_date=monthly_from, to_date=to_str
        )
        if monthly_df.empty or len(monthly_df) < rsi_period + 2:
            return None
        monthly_rsi_series = compute_wilder_rsi(monthly_df["close"], period=rsi_period)
        if monthly_rsi_series.empty:
            return None
        monthly_rsi = float(monthly_rsi_series.iloc[-1])

        last_daily = daily_df.iloc[-1]
        price = live_ltp if (live_ltp and live_ltp > 0) else float(last_daily["close"])
        vol = live_volume if (live_volume and live_volume > 0) else float(last_daily["volume"])
        vol_price_inr = price * vol

        if len(daily_df) >= 22:
            p_1m_ago = float(daily_df.iloc[-22]["close"])
            ret_1m_pct = ((price - p_1m_ago) / p_1m_ago) * 100.0 if p_1m_ago > 0 else 0.0
        else:
            ret_1m_pct = 0.0

        return {
            "price": round(price, 2),
            "volume": int(vol),
            "vol_price_inr": round(vol_price_inr, 2),
            "vol_price_m": round(vol_price_inr / 1e6, 2),
            "monthly_rsi": round(monthly_rsi, 2),
            "weekly_rsi": round(weekly_rsi, 2),
            "daily_rsi": round(daily_rsi, 2),
            "prev_day_rsi": round(prev_day_rsi, 2),
            "ret_1m_pct": round(ret_1m_pct, 2),
        }

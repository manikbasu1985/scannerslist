"""
Upstox API v3 Client for NSE Equity Scanning.

Endpoints used (2026 Upstox Developer API v3):
1. NSE Instrument Master (BOD JSON.gz):
   https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz
2. Market Quote LTP V3 (batch up to 500 keys):
   https://api.upstox.com/v3/market-quote/ltp
3. Historical Candle Data V3:
   https://api.upstox.com/v3/historical-candle/{instrument_key}/{unit}/{interval}/{to_date}/{from_date}
"""

from __future__ import annotations

import gzip
import json
import time
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote

import pandas as pd
import requests


NSE_INSTRUMENTS_URL = (
    "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
)
UPSTOX_V3_BASE = "https://api.upstox.com/v3"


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
        Filters strictly for NSE_EQ segment and EQ series (regular equities).
        """
        resp = requests.get(NSE_INSTRUMENTS_URL, timeout=30)
        resp.raise_for_status()
        raw_bytes = gzip.decompress(resp.content)
        records = json.loads(raw_bytes.decode("utf-8"))

        eq_rows = [
            {
                "symbol": item.get("trading_symbol", "").strip().upper(),
                "name": item.get("name", "").strip(),
                "instrument_key": item.get("instrument_key", "").strip(),
                "isin": item.get("isin", "").strip(),
                "exchange_token": str(item.get("exchange_token", "")),
            }
            for item in records
            if item.get("segment") == "NSE_EQ"
            and item.get("instrument_type") == "EQ"
            and item.get("trading_symbol")
        ]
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
                return True, "Upstox API v3 token verified."
            if r.status_code == 401:
                return False, "401 Unauthorized: Access token expired or invalid. Generate a fresh daily token."
            return False, f"HTTP {r.status_code}: {r.text[:200]}"
        except requests.RequestException as exc:
            return False, f"Connection error: {exc}"

    def get_ltp_quotes(
        self, instrument_keys: List[str], batch_size: int = 200
    ) -> Dict[str, Dict]:
        """
        Fetch LTP, volume, and previous close (cp) via Upstox V3 LTP Quotes endpoint.
        Returns dict keyed by instrument_key.
        """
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
        """
        Fetch historical candles from Upstox V3:
        GET /v3/historical-candle/{instrument_key}/{unit}/{interval}/{to_date}/{from_date}

        Each candle array: [timestamp, open, high, low, close, volume, oi]
        Returns DataFrame sorted ascending by timestamp.
        """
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

    def get_stock_technicals(
        self,
        instrument_key: str,
        sma_period: int = 50,
        live_ltp: Optional[float] = None,
    ) -> Optional[Dict]:
        """
        Compute all technical scanner metrics for one stock using 2 V3 historical calls:
        1. Daily candles (last ~160 calendar days) -> SMA(N), current price fallback, 1D return
        2. Monthly candles (since 2000-01-01) -> All-Time High (ATH), Price * Vol (1M)
        """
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

        # All-Time High across monthly history + recent daily highs + live price
        ath = float(max(monthly_df["high"].max(), daily_df["high"].max(), price))

        # TradingView 'Price * vol, 1M': Monthly close * Monthly volume (INR)
        # Use latest completed or current active month whichever is larger to avoid 1st-of-month dip
        if len(monthly_df) >= 2:
            curr_m_pv = float(monthly_df.iloc[-1]["close"] * monthly_df.iloc[-1]["volume"])
            prev_m_pv = float(monthly_df.iloc[-2]["close"] * monthly_df.iloc[-2]["volume"])
            price_vol_1m = max(curr_m_pv, prev_m_pv)
        else:
            price_vol_1m = float(monthly_df.iloc[-1]["close"] * monthly_df.iloc[-1]["volume"])

        # TradingView: "High, All Time above Price by X%" => ((ATH - Price) / Price) * 100
        ath_above_price_pct = ((ath - price) / price) * 100.0 if price > 0 else 999.0
        # Also compute standard drawdown from ATH => ((ATH - Price) / ATH) * 100
        pct_below_ath = ((ath - price) / ath) * 100.0 if ath > 0 else 999.0

        pct_above_sma = ((price - sma_val) / sma_val) * 100.0 if sma_val > 0 else 0.0

        # 1-Month price momentum (%)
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
            "price_vol_1m_m": round(price_vol_1m / 1e6, 2),  # in Million INR
            "ret_1m_pct": round(ret_1m_pct, 2),
        }

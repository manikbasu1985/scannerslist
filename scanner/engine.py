"""
Core 2-Stage Scanner Pipeline.

Stage 1 (Technicals via Upstox API v3 — or Yahoo Finance Fallback for Demo Mode):
  - Exchange: NSE (NSE_EQ / EQ)
  - Price >= min_price (default 20 INR)
  - Price >= SMA(sma_period) (default 50)
  - All-Time High above Price by [ath_min_pct, ath_max_pct] (default 0% to 20%)
  - Price * Vol (1M) > min_pv_1m_m Million INR (default 1 M INR)

Stage 2 (Fundamentals via yfinance — runs only on Stage 1 technical survivors):
  - Market Cap >= min_mkt_cap_m Million INR (default 50 M INR = 5 Cr INR)
  - Enriches ROE, Revenue Growth, Earnings Growth, Operating Margin, P/E, D/E
  - Generates Fundamental Score (0-100) and "Why It's Performing Well" summary
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

import pandas as pd
import yfinance as yf

from scanner.fundamentals import fetch_fundamentals_yf
from scanner.upstox_client import UpstoxClient


@dataclass
class ScanConfig:
    min_price: float = 20.0
    enable_sma_filter: bool = True
    sma_period: int = 50
    enable_ath_filter: bool = True
    ath_min_pct: float = 0.0
    ath_max_pct: float = 20.0
    enable_mkt_cap_filter: bool = True
    min_mkt_cap_m: float = 50.0          # 50 Million INR = ₹5 Crore
    enable_pv_1m_filter: bool = True
    min_pv_1m_m: float = 1.0             # 1 Million INR = ₹10 Lakh
    min_fundamental_score: int = 0       # Optional extra quality filter
    max_workers: int = 6                 # Keeps Upstox well under 50 req/sec


def _fetch_yf_technicals_fallback(symbol: str, sma_period: int = 50) -> Optional[Dict]:
    """Fallback technical data fetcher via yfinance when user runs in Demo Mode."""
    try:
        tk = yf.Ticker(f"{symbol}.NS")
        hist = tk.history(period="max", interval="1mo", auto_adjust=False)
        daily = tk.history(period="6mo", interval="1d", auto_adjust=False)
        if hist.empty or daily.empty or len(daily) < sma_period:
            return None

        price = float(daily["Close"].iloc[-1])
        sma_val = float(daily["Close"].tail(sma_period).mean())
        ath = float(max(hist["High"].max(), daily["High"].max(), price))

        if len(hist) >= 2:
            pv1 = float(hist["Close"].iloc[-1] * hist["Volume"].iloc[-1])
            pv2 = float(hist["Close"].iloc[-2] * hist["Volume"].iloc[-2])
            price_vol_1m = max(pv1, pv2)
        else:
            price_vol_1m = float(hist["Close"].iloc[-1] * hist["Volume"].iloc[-1])

        ath_above_price_pct = ((ath - price) / price) * 100.0 if price > 0 else 999.0
        pct_below_ath = ((ath - price) / ath) * 100.0 if ath > 0 else 999.0
        pct_above_sma = ((price - sma_val) / sma_val) * 100.0 if sma_val > 0 else 0.0

        if len(daily) >= 22:
            p_1m = float(daily["Close"].iloc[-22])
            ret_1m_pct = ((price - p_1m) / p_1m) * 100.0 if p_1m > 0 else 0.0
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
    except Exception:
        return None


def _passes_technicals(tech: Dict, cfg: ScanConfig) -> bool:
    if tech["price"] < cfg.min_price:
        return False
    if cfg.enable_sma_filter and tech["price"] < tech["sma"]:
        return False
    if cfg.enable_ath_filter:
        if not (cfg.ath_min_pct <= tech["ath_above_price_pct"] <= cfg.ath_max_pct):
            return False
    if cfg.enable_pv_1m_filter and tech["price_vol_1m_m"] <= cfg.min_pv_1m_m:
        return False
    return True


def run_scan(
    symbols: List[str],
    cfg: ScanConfig,
    upstox_client: Optional[UpstoxClient] = None,
    nse_master_df: Optional[pd.DataFrame] = None,
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> pd.DataFrame:
    """
    Execute full 2-stage scan.
    If `upstox_client` is provided, uses Upstox API v3 for Stage 1 technicals.
    Otherwise runs in Demo Mode using Yahoo Finance fallback.
    """
    use_upstox = upstox_client is not None and nse_master_df is not None
    clean_symbols = [s.strip().upper() for s in symbols if s.strip()]

    # Build lookup map from Upstox NSE master
    sym_to_key: Dict[str, str] = {}
    sym_to_name: Dict[str, str] = {}
    ltp_map: Dict[str, Dict] = {}

    if use_upstox:
        if progress_cb:
            progress_cb(0.05, "Mapping symbols to Upstox NSE_EQ instrument keys...")
        subset = nse_master_df[nse_master_df["symbol"].isin(clean_symbols)]
        sym_to_key = dict(zip(subset["symbol"], subset["instrument_key"]))
        sym_to_name = dict(zip(subset["symbol"], subset["name"]))
        valid_symbols = [s for s in clean_symbols if s in sym_to_key]

        if progress_cb:
            progress_cb(0.10, f"Fetching live V3 LTP quotes for {len(valid_symbols)} stocks...")
        keys = [sym_to_key[s] for s in valid_symbols]
        ltp_map = upstox_client.get_ltp_quotes(keys)

        # Fast pre-filter by Price >= min_price before historical candle calls!
        valid_symbols = [
            s
            for s in valid_symbols
            if (ltp_map.get(sym_to_key[s], {}).get("ltp", 0) >= cfg.min_price)
            or (sym_to_key[s] not in ltp_map)
        ]
    else:
        valid_symbols = clean_symbols

    if not valid_symbols:
        return pd.DataFrame()

    # Stage 1: Technical Scan (parallel with controlled worker count)
    stage1_survivors: List[Dict] = []
    total_s1 = len(valid_symbols)

    def _eval_stage1(sym: str) -> Optional[Dict]:
        if use_upstox:
            ikey = sym_to_key[sym]
            live_ltp = ltp_map.get(ikey, {}).get("ltp")
            tech = upstox_client.get_stock_technicals(
                ikey, sma_period=cfg.sma_period, live_ltp=live_ltp
            )
            data_src = "Upstox V3"
        else:
            tech = _fetch_yf_technicals_fallback(sym, sma_period=cfg.sma_period)
            data_src = "Demo (yfinance)"

        if not tech or not _passes_technicals(tech, cfg):
            return None

        return {
            "Symbol": sym,
            "Company": sym_to_name.get(sym, sym),
            "Exchange": "NSE",
            "Data_Source": data_src,
            **tech,
        }

    done_s1 = 0
    with ThreadPoolExecutor(max_workers=cfg.max_workers) as pool:
        futures = {pool.submit(_eval_stage1, sym): sym for sym in valid_symbols}
        for fut in as_completed(futures):
            done_s1 += 1
            res = fut.result()
            if res:
                stage1_survivors.append(res)
            if progress_cb:
                pct = 0.12 + 0.53 * (done_s1 / total_s1)
                progress_cb(
                    pct,
                    f"Stage 1 (Technicals): {done_s1}/{total_s1} scanned | {len(stage1_survivors)} passed",
                )

    if not stage1_survivors:
        return pd.DataFrame()

    # Stage 2: Fundamental Enrichment + Market Cap Filter
    final_rows: List[Dict] = []
    total_s2 = len(stage1_survivors)
    done_s2 = 0

    def _eval_stage2(row: Dict) -> Optional[Dict]:
        fund = fetch_fundamentals_yf(row["Symbol"])
        mkt_cap_m = fund.get("market_cap_m")

        if cfg.enable_mkt_cap_filter:
            if mkt_cap_m is None or mkt_cap_m < cfg.min_mkt_cap_m:
                return None

        if fund.get("fundamental_score", 0) < cfg.min_fundamental_score:
            return None

        merged = {**row, **fund}
        return merged

    with ThreadPoolExecutor(max_workers=min(8, cfg.max_workers + 2)) as pool:
        futures = {pool.submit(_eval_stage2, r): r for r in stage1_survivors}
        for fut in as_completed(futures):
            done_s2 += 1
            merged = fut.result()
            if merged:
                final_rows.append(merged)
            if progress_cb:
                pct = 0.65 + 0.35 * (done_s2 / total_s2)
                progress_cb(
                    pct,
                    f"Stage 2 (Fundamentals): {done_s2}/{total_s2} enriched | {len(final_rows)} final matches",
                )

    if not final_rows:
        return pd.DataFrame()

    df = pd.DataFrame(final_rows)
    df = df.sort_values(
        by=["fundamental_score", "ath_above_price_pct"],
        ascending=[False, True],
    ).reset_index(drop=True)
    return df

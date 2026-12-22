"""
Core 2-Stage Scanner Pipelines (Pure NSE Equities Only — No ETFs/Bonds/MFs):
  1. Momentum Scan
  2. RSI Momentum Scanner
  3. Bullish Momentum Pivot Scanner
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

import pandas as pd
import yfinance as yf

from scanner.fundamentals import fetch_fundamentals_yf
from scanner.upstox_client import (
    UpstoxClient,
    analyze_pivot_signals,
    compute_wilder_rsi,
    is_pure_equity,
)


@dataclass
class MomentumScanConfig:
    min_price: float = 20.0
    enable_sma_filter: bool = True
    sma_period: int = 50
    enable_ath_filter: bool = True
    ath_min_pct: float = 0.0
    ath_max_pct: float = 20.0
    enable_mkt_cap_filter: bool = True
    min_mkt_cap_m: float = 50.0
    enable_pv_1m_filter: bool = True
    min_pv_1m_m: float = 1.0
    min_fundamental_score: int = 0
    max_workers: int = 6


@dataclass
class RsiScanConfig:
    rsi_period: int = 14
    enable_monthly_rsi: bool = True
    min_monthly_rsi: float = 60.0
    enable_weekly_rsi: bool = True
    min_weekly_rsi: float = 60.0
    enable_daily_crossover: bool = True
    daily_rsi_above: float = 50.0
    prev_day_rsi_below: float = 50.0
    enable_vol_price_filter: bool = True
    min_vol_price_m: float = 1.0
    enable_mkt_cap_band: bool = True
    min_mkt_cap_cr: float = 2500.0
    max_mkt_cap_cr: float = 25000.0
    mkt_cap_sort: str = "Descending"
    min_fundamental_score: int = 0
    max_workers: int = 6


@dataclass
class PivotScanConfig:
    enable_above_monthly_pivot: bool = True       # a. Price > Monthly Pivot
    enable_above_weekly_pivot: bool = True        # b. Price > Weekly Pivot
    enable_rising_monthly_pivot: bool = True      # c. Prev Monthly Pivot < Current Monthly Pivot
    enable_resistance_crossover: bool = True      # d. Cross over Monthly R1 or Weekly R1 or Weekly R2
    include_retest_bounces: bool = True           # Also include recent R1/R2 breakouts currently retesting & bouncing
    min_fundamental_score: int = 0
    max_workers: int = 6


# ---------- DEMO MODE FALLBACKS (yfinance) ----------
def _yf_to_candle_df(hist: pd.DataFrame) -> pd.DataFrame:
    if hist.empty:
        return pd.DataFrame()
    df = hist.reset_index().rename(
        columns={
            "Date": "timestamp", "Datetime": "timestamp",
            "Open": "open", "High": "high", "Low": "low", "Close": "close", "Volume": "volume",
        }
    )
    return df[["timestamp", "open", "high", "low", "close", "volume"]].dropna().reset_index(drop=True)


def _fetch_yf_momentum_fallback(symbol: str, sma_period: int = 50) -> Optional[Dict]:
    try:
        tk = yf.Ticker(f"{symbol}.NS")
        hist = tk.history(period="max", interval="1mo", auto_adjust=False)
        daily = tk.history(period="6mo", interval="1d", auto_adjust=False)
        if hist.empty or daily.empty or len(daily) < sma_period:
            return None
        price = float(daily["Close"].iloc[-1])
        sma_val = float(daily["Close"].tail(sma_period).mean())
        ath = float(max(hist["High"].max(), daily["High"].max(), price))
        price_vol_1m = (
            max(float(hist["Close"].iloc[-1] * hist["Volume"].iloc[-1]), float(hist["Close"].iloc[-2] * hist["Volume"].iloc[-2]))
            if len(hist) >= 2
            else float(hist["Close"].iloc[-1] * hist["Volume"].iloc[-1])
        )
        ath_above_price_pct = ((ath - price) / price) * 100.0 if price > 0 else 999.0
        pct_below_ath = ((ath - price) / ath) * 100.0 if ath > 0 else 999.0
        pct_above_sma = ((price - sma_val) / sma_val) * 100.0 if sma_val > 0 else 0.0
        ret_1m_pct = (
            ((price - float(daily["Close"].iloc[-22])) / float(daily["Close"].iloc[-22])) * 100.0
            if len(daily) >= 22 and float(daily["Close"].iloc[-22]) > 0
            else 0.0
        )
        return {
            "price": round(price, 2), "sma": round(sma_val, 2), "pct_above_sma": round(pct_above_sma, 2),
            "ath": round(ath, 2), "ath_above_price_pct": round(ath_above_price_pct, 2),
            "pct_below_ath": round(pct_below_ath, 2), "price_vol_1m_inr": round(price_vol_1m, 2),
            "price_vol_1m_m": round(price_vol_1m / 1e6, 2), "ret_1m_pct": round(ret_1m_pct, 2),
        }
    except Exception:
        return None


def _fetch_yf_rsi_fallback(symbol: str, rsi_period: int = 14) -> Optional[Dict]:
    try:
        tk = yf.Ticker(f"{symbol}.NS")
        daily = tk.history(period="6mo", interval="1d", auto_adjust=False)
        if daily.empty or len(daily) < rsi_period + 5:
            return None
        d_rsi = compute_wilder_rsi(daily["Close"], period=rsi_period)
        if len(d_rsi) < 2:
            return None
        weekly = tk.history(period="3y", interval="1wk", auto_adjust=False)
        monthly = tk.history(period="10y", interval="1mo", auto_adjust=False)
        if weekly.empty or monthly.empty:
            return None
        w_rsi = compute_wilder_rsi(weekly["Close"], period=rsi_period)
        m_rsi = compute_wilder_rsi(monthly["Close"], period=rsi_period)
        if w_rsi.empty or m_rsi.empty:
            return None
        price = float(daily["Close"].iloc[-1])
        vol = float(daily["Volume"].iloc[-1])
        vol_price_inr = price * vol
        ret_1m_pct = (
            ((price - float(daily["Close"].iloc[-22])) / float(daily["Close"].iloc[-22])) * 100.0
            if len(daily) >= 22 and float(daily["Close"].iloc[-22]) > 0
            else 0.0
        )
        return {
            "price": round(price, 2), "volume": int(vol), "vol_price_inr": round(vol_price_inr, 2),
            "vol_price_m": round(vol_price_inr / 1e6, 2), "monthly_rsi": round(float(m_rsi.iloc[-1]), 2),
            "weekly_rsi": round(float(w_rsi.iloc[-1]), 2), "daily_rsi": round(float(d_rsi.iloc[-1]), 2),
            "prev_day_rsi": round(float(d_rsi.iloc[-2]), 2), "ret_1m_pct": round(ret_1m_pct, 2),
        }
    except Exception:
        return None


def _fetch_yf_pivot_fallback(symbol: str) -> Optional[Dict]:
    try:
        tk = yf.Ticker(f"{symbol}.NS")
        daily_df = _yf_to_candle_df(tk.history(period="2mo", interval="1d", auto_adjust=False))
        weekly_df = _yf_to_candle_df(tk.history(period="3mo", interval="1wk", auto_adjust=False))
        monthly_df = _yf_to_candle_df(tk.history(period="6mo", interval="1mo", auto_adjust=False))
        return analyze_pivot_signals(daily_df, weekly_df, monthly_df)
    except Exception:
        return None


def sort_rsi_results(df: pd.DataFrame, mkt_cap_sort: str) -> pd.DataFrame:
    if df is None or df.empty:
        return df
    if mkt_cap_sort == "Ascending":
        return df.sort_values(by=["market_cap_cr", "fundamental_score"], ascending=[True, False], na_position="last").reset_index(drop=True)
    if mkt_cap_sort == "Descending":
        return df.sort_values(by=["market_cap_cr", "fundamental_score"], ascending=[False, False], na_position="last").reset_index(drop=True)
    return df.sort_values(by=["fundamental_score", "daily_rsi"], ascending=[False, False], na_position="last").reset_index(drop=True)


# ---------- SCANNER 1: MOMENTUM SCAN ----------
def _passes_momentum(tech: Dict, cfg: MomentumScanConfig) -> bool:
    if tech["price"] < cfg.min_price:
        return False
    if cfg.enable_sma_filter and tech["price"] < tech["sma"]:
        return False
    if cfg.enable_ath_filter and not (cfg.ath_min_pct <= tech["ath_above_price_pct"] <= cfg.ath_max_pct):
        return False
    if cfg.enable_pv_1m_filter and tech["price_vol_1m_m"] <= cfg.min_pv_1m_m:
        return False
    return True


def run_momentum_scan(
    symbols: List[str], cfg: MomentumScanConfig, upstox_client: Optional[UpstoxClient] = None,
    nse_master_df: Optional[pd.DataFrame] = None, progress_cb: Optional[Callable[[float, str], None]] = None,
) -> pd.DataFrame:
    use_upstox = upstox_client is not None and nse_master_df is not None
    clean_symbols = [s.strip().upper() for s in symbols if s.strip() and is_pure_equity(s)]
    sym_to_key, sym_to_name, ltp_map = {}, {}, {}

    if use_upstox:
        if progress_cb:
            progress_cb(0.05, "Mapping pure-equity symbols to Upstox NSE_EQ keys...")
        subset = nse_master_df[nse_master_df["symbol"].isin(clean_symbols)]
        sym_to_key = dict(zip(subset["symbol"], subset["instrument_key"]))
        sym_to_name = dict(zip(subset["symbol"], subset["name"]))
        valid_symbols = [s for s in clean_symbols if s in sym_to_key]
        if progress_cb:
            progress_cb(0.10, f"Fetching live V3 LTP quotes for {len(valid_symbols)} stocks...")
        ltp_map = upstox_client.get_ltp_quotes([sym_to_key[s] for s in valid_symbols])
        valid_symbols = [
            s for s in valid_symbols
            if (ltp_map.get(sym_to_key[s], {}).get("ltp", 0) >= cfg.min_price) or (sym_to_key[s] not in ltp_map)
        ]
    else:
        valid_symbols = clean_symbols

    if not valid_symbols:
        return pd.DataFrame()

    stage1_survivors: List[Dict] = []
    total_s1 = len(valid_symbols)

    def _eval_s1(sym: str) -> Optional[Dict]:
        if use_upstox:
            ikey = sym_to_key[sym]
            tech = upstox_client.get_stock_technicals(ikey, cfg.sma_period, ltp_map.get(ikey, {}).get("ltp"))
            data_src = "Upstox V3"
        else:
            tech = _fetch_yf_momentum_fallback(sym, cfg.sma_period)
            data_src = "Demo (yfinance)"
        if not tech or not _passes_momentum(tech, cfg):
            return None
        return {"Symbol": sym, "Company": sym_to_name.get(sym, sym), "Exchange": "NSE", "Data_Source": data_src, **tech}

    done_s1 = 0
    with ThreadPoolExecutor(max_workers=cfg.max_workers) as pool:
        for fut in as_completed({pool.submit(_eval_s1, sym): sym for sym in valid_symbols}):
            done_s1 += 1
            res = fut.result()
            if res:
                stage1_survivors.append(res)
            if progress_cb:
                progress_cb(0.12 + 0.53 * (done_s1 / total_s1), f"Stage 1 (Momentum): {done_s1}/{total_s1} | {len(stage1_survivors)} passed")

    if not stage1_survivors:
        return pd.DataFrame()

    final_rows: List[Dict] = []
    total_s2, done_s2 = len(stage1_survivors), 0

    def _eval_s2(row: Dict) -> Optional[Dict]:
        fund = fetch_fundamentals_yf(row["Symbol"])
        if fund is None:
            return None
        mkt_cap_m = fund.get("market_cap_m")
        if cfg.enable_mkt_cap_filter and (mkt_cap_m is None or mkt_cap_m < cfg.min_mkt_cap_m):
            return None
        if fund.get("fundamental_score", 0) < cfg.min_fundamental_score:
            return None
        return {**row, **fund}

    with ThreadPoolExecutor(max_workers=min(8, cfg.max_workers + 2)) as pool:
        for fut in as_completed({pool.submit(_eval_s2, r): r for r in stage1_survivors}):
            done_s2 += 1
            merged = fut.result()
            if merged:
                final_rows.append(merged)
            if progress_cb:
                progress_cb(0.65 + 0.35 * (done_s2 / total_s2), f"Stage 2 (Fundamentals): {done_s2}/{total_s2} | {len(final_rows)} matched")

    if not final_rows:
        return pd.DataFrame()
    return pd.DataFrame(final_rows).sort_values(by=["fundamental_score", "ath_above_price_pct"], ascending=[False, True]).reset_index(drop=True)


# ---------- SCANNER 2: RSI MOMENTUM SCANNER ----------
def _passes_rsi_momentum(tech: Dict, cfg: RsiScanConfig) -> bool:
    if cfg.enable_monthly_rsi and tech["monthly_rsi"] <= cfg.min_monthly_rsi:
        return False
    if cfg.enable_weekly_rsi and tech["weekly_rsi"] <= cfg.min_weekly_rsi:
        return False
    if cfg.enable_daily_crossover:
        if not (tech["daily_rsi"] > cfg.daily_rsi_above and tech["prev_day_rsi"] < cfg.prev_day_rsi_below):
            return False
    if cfg.enable_vol_price_filter and tech["vol_price_m"] <= cfg.min_vol_price_m:
        return False
    return True


def run_rsi_scan(
    symbols: List[str], cfg: RsiScanConfig, upstox_client: Optional[UpstoxClient] = None,
    nse_master_df: Optional[pd.DataFrame] = None, progress_cb: Optional[Callable[[float, str], None]] = None,
) -> pd.DataFrame:
    use_upstox = upstox_client is not None and nse_master_df is not None
    clean_symbols = [s.strip().upper() for s in symbols if s.strip() and is_pure_equity(s)]
    sym_to_key, sym_to_name, ltp_map = {}, {}, {}

    if use_upstox:
        if progress_cb:
            progress_cb(0.05, "Mapping pure-equity symbols to Upstox NSE_EQ keys...")
        subset = nse_master_df[nse_master_df["symbol"].isin(clean_symbols)]
        sym_to_key = dict(zip(subset["symbol"], subset["instrument_key"]))
        sym_to_name = dict(zip(subset["symbol"], subset["name"]))
        valid_symbols = [s for s in clean_symbols if s in sym_to_key]
        if progress_cb:
            progress_cb(0.10, f"Fetching live V3 LTP quotes for {len(valid_symbols)} stocks...")
        ltp_map = upstox_client.get_ltp_quotes([sym_to_key[s] for s in valid_symbols])
    else:
        valid_symbols = clean_symbols

    if not valid_symbols:
        return pd.DataFrame()

    stage1_survivors: List[Dict] = []
    total_s1 = len(valid_symbols)

    def _eval_s1(sym: str) -> Optional[Dict]:
        if use_upstox:
            ikey = sym_to_key[sym]
            q = ltp_map.get(ikey, {})
            tech = upstox_client.get_rsi_momentum_technicals(ikey, cfg.rsi_period, q.get("ltp"), q.get("volume"))
            data_src = "Upstox V3"
        else:
            tech = _fetch_yf_rsi_fallback(sym, cfg.rsi_period)
            data_src = "Demo (yfinance)"
        if not tech or not _passes_rsi_momentum(tech, cfg):
            return None
        return {"Symbol": sym, "Company": sym_to_name.get(sym, sym), "Exchange": "NSE", "Data_Source": data_src, **tech}

    done_s1 = 0
    with ThreadPoolExecutor(max_workers=cfg.max_workers) as pool:
        for fut in as_completed({pool.submit(_eval_s1, sym): sym for sym in valid_symbols}):
            done_s1 += 1
            res = fut.result()
            if res:
                stage1_survivors.append(res)
            if progress_cb:
                progress_cb(0.12 + 0.53 * (done_s1 / total_s1), f"Stage 1 (Multi-TF RSI): {done_s1}/{total_s1} | {len(stage1_survivors)} passed")

    if not stage1_survivors:
        return pd.DataFrame()

    final_rows: List[Dict] = []
    total_s2, done_s2 = len(stage1_survivors), 0

    def _eval_s2(row: Dict) -> Optional[Dict]:
        fund = fetch_fundamentals_yf(row["Symbol"])
        if fund is None:
            return None
        mkt_cap_cr = fund.get("market_cap_cr")
        if cfg.enable_mkt_cap_band and (mkt_cap_cr is None or not (cfg.min_mkt_cap_cr < mkt_cap_cr < cfg.max_mkt_cap_cr)):
            return None
        if fund.get("fundamental_score", 0) < cfg.min_fundamental_score:
            return None
        return {**row, **fund}

    with ThreadPoolExecutor(max_workers=min(8, cfg.max_workers + 2)) as pool:
        for fut in as_completed({pool.submit(_eval_s2, r): r for r in stage1_survivors}):
            done_s2 += 1
            merged = fut.result()
            if merged:
                final_rows.append(merged)
            if progress_cb:
                progress_cb(0.65 + 0.35 * (done_s2 / total_s2), f"Stage 2 (Fundamentals): {done_s2}/{total_s2} | {len(final_rows)} matched")

    if not final_rows:
        return pd.DataFrame()
    return sort_rsi_results(pd.DataFrame(final_rows), cfg.mkt_cap_sort)


# ---------- SCANNER 3: BULLISH MOMENTUM PIVOT SCANNER ----------
def _passes_pivot_momentum(tech: Dict, cfg: PivotScanConfig) -> bool:
    if cfg.enable_above_monthly_pivot and tech["price"] <= tech["monthly_pivot"]:
        return False
    if cfg.enable_above_weekly_pivot and tech["price"] <= tech["weekly_pivot"]:
        return False
    if cfg.enable_rising_monthly_pivot and not (tech["prev_monthly_pivot"] < tech["monthly_pivot"]):
        return False
    if cfg.enable_resistance_crossover:
        passed_trigger = tech["any_r_crossover"] or (cfg.include_retest_bounces and tech["has_retest_bounce"])
        if not passed_trigger:
            return False
    return True


def run_pivot_scan(
    symbols: List[str], cfg: PivotScanConfig, upstox_client: Optional[UpstoxClient] = None,
    nse_master_df: Optional[pd.DataFrame] = None, progress_cb: Optional[Callable[[float, str], None]] = None,
) -> pd.DataFrame:
    use_upstox = upstox_client is not None and nse_master_df is not None
    clean_symbols = [s.strip().upper() for s in symbols if s.strip() and is_pure_equity(s)]
    sym_to_key, sym_to_name, ltp_map = {}, {}, {}

    if use_upstox:
        if progress_cb:
            progress_cb(0.05, "Mapping pure-equity symbols to Upstox NSE_EQ keys...")
        subset = nse_master_df[nse_master_df["symbol"].isin(clean_symbols)]
        sym_to_key = dict(zip(subset["symbol"], subset["instrument_key"]))
        sym_to_name = dict(zip(subset["symbol"], subset["name"]))
        valid_symbols = [s for s in clean_symbols if s in sym_to_key]
        if progress_cb:
            progress_cb(0.10, f"Fetching live V3 LTP quotes for {len(valid_symbols)} stocks...")
        ltp_map = upstox_client.get_ltp_quotes([sym_to_key[s] for s in valid_symbols])
    else:
        valid_symbols = clean_symbols

    if not valid_symbols:
        return pd.DataFrame()

    stage1_survivors: List[Dict] = []
    total_s1 = len(valid_symbols)

    def _eval_s1(sym: str) -> Optional[Dict]:
        if use_upstox:
            ikey = sym_to_key[sym]
            tech = upstox_client.get_pivot_technicals(ikey, live_ltp=ltp_map.get(ikey, {}).get("ltp"))
            data_src = "Upstox V3"
        else:
            tech = _fetch_yf_pivot_fallback(sym)
            data_src = "Demo (yfinance)"
        if not tech or not _passes_pivot_momentum(tech, cfg):
            return None
        return {"Symbol": sym, "Company": sym_to_name.get(sym, sym), "Exchange": "NSE", "Data_Source": data_src, **tech}

    done_s1 = 0
    with ThreadPoolExecutor(max_workers=cfg.max_workers) as pool:
        for fut in as_completed({pool.submit(_eval_s1, sym): sym for sym in valid_symbols}):
            done_s1 += 1
            res = fut.result()
            if res:
                stage1_survivors.append(res)
            if progress_cb:
                progress_cb(0.12 + 0.53 * (done_s1 / total_s1), f"Stage 1 (Floor Pivots): {done_s1}/{total_s1} | {len(stage1_survivors)} passed")

    if not stage1_survivors:
        return pd.DataFrame()

    final_rows: List[Dict] = []
    total_s2, done_s2 = len(stage1_survivors), 0

    def _eval_s2(row: Dict) -> Optional[Dict]:
        fund = fetch_fundamentals_yf(row["Symbol"])
        if fund is None:
            return None
        if fund.get("fundamental_score", 0) < cfg.min_fundamental_score:
            return None
        return {**row, **fund}

    with ThreadPoolExecutor(max_workers=min(8, cfg.max_workers + 2)) as pool:
        for fut in as_completed({pool.submit(_eval_s2, r): r for r in stage1_survivors}):
            done_s2 += 1
            merged = fut.result()
            if merged:
                final_rows.append(merged)
            if progress_cb:
                progress_cb(0.65 + 0.35 * (done_s2 / total_s2), f"Stage 2 (Fundamentals): {done_s2}/{total_s2} | {len(final_rows)} matched")

    if not final_rows:
        return pd.DataFrame()

    return (
        pd.DataFrame(final_rows)
        .sort_values(by=["has_retest_bounce", "fundamental_score"], ascending=[False, False])
        .reset_index(drop=True)
    )

# Wireframe, Process Flow & System Architecture (v2 — Light Theme & Pure Equity Filter)

This project implements **two** pure-equity NSE stock scanners inside a light-themed Streamlit Community Cloud app powered by **Upstox API v3** and **Yahoo Finance fundamentals**.

---

## 1. Pure-Equity Guard (No ETFs, Bonds, Mutual Funds, SGBs, REITs)
Two independent filtering layers ensure only corporate stocks are scanned:
1. **Upstox Master Filter (`scanner/upstox_client.py`)**:
   - Keeps only `segment == "NSE_EQ"` and `instrument_type == "EQ"`.
   - Enforces Indian ISIN rule: must start with `INE` (automatically removes `INF*` ETFs/Mutual Funds and `IN00*` G-Secs/SGBs/T-Bills) and excludes debt/debenture/preference ISIN asset codes (`04`, `07`, `08`, `14`).
   - Excludes symbols/names matching ETF, BEES, BOND, NCD, GILT, SGB, LIQUID, MUTUAL FUND, REIT, InvIT.
2. **Stage 2 Fundamental Filter (`scanner/fundamentals.py`)**:
   - Verifies `quoteType == "EQUITY"` from `yfinance` and re-checks the full company name so even Demo Mode and Custom Watchlists remain ETF/bond-free.

---

## 2. Scanner Definitions

### Scanner A: `Momentum Scan`
- `Price >= 20 INR` | `Price >= SMA(50)` | `ATH above Price by 0% to 20%`
- `Price * Vol (1M) > 1 M INR` | `Market Cap >= 50 M INR` (₹5 Cr)

### Scanner B: `RSI Momentum Scanner`
- `Monthly RSI(14) > 60` | `Weekly RSI(14) > 60`
- `Daily RSI(14) > 50` **AND** `Previous Day RSI(14) < 50`
- `Volume * Price > 1 M INR` (₹10 Lakh)
- `Market Cap > ₹2,500 Cr` and `< Large Cap Cutoff` (default ₹25,000 Cr, tweakable)
- **Market Cap Sort Order**: Instant toggle between **Descending (High → Low)** and **Ascending (Low → High)** without re-running the scan.

---

## 3. UI Theme & Credentials
- **Light Theme** configured in `.streamlit/config.toml` (`base = "light"`, white canvas, soft slate sidebar, `plotly_white` charts).
- **Hidden API Credentials**: Collapsible `🔐 API Credentials` expander stays collapsed when `UPSTOX_ACCESS_TOKEN` is set in Streamlit Secrets.

# Wireframe, Process Flow & System Architecture

This document records the complete end-to-end design, UI wireframe, API mapping, mathematical filter definitions, and deployment architecture for the **NSE ATH Momentum & Fundamental Scanner**.

---

## 1. Requirement Extraction (From TradingView Screener Screenshot)

| # | Screenshot Filter | Exact Mathematical Rule Implemented | Data Source | Tweakable in UI? |
|---|---|---|---|---|
| 1 | `IN` / `NSE` | `segment == "NSE_EQ"` and `instrument_type == "EQ"` | Upstox NSE BOD JSON (`NSE.json.gz`) | Universe Selector |
| 2 | `Price ≥ 20 INR` | `LTP >= min_price` (default `20.0`) | Upstox V3 LTP Quote | Yes (Number Input) |
| 3 | `Price ≥ SMA, 50` | `LTP >= mean(last 50 daily closes)` | Upstox V3 Historical Daily Candles | Yes (Toggle + Period) |
| 4 | `High, All Time above Price by 0% to 20%` | `0.0 <= ((ATH - LTP) / LTP) * 100 <= 20.0` | Upstox V3 Monthly Candles (since 2000) + Daily Highs | Yes (Range Slider 0–50%) |
| 5 | `Mkt cap ≥ 50 M INR` | `MarketCap_INR / 1e6 >= 50.0` (₹5 Crore) | Yahoo Finance (`.NS`) | Yes (Number Input) |
| 6 | `Price × vol, 1M > 1 M INR` | `(Monthly_Close * Monthly_Volume) / 1e6 > 1.0` (₹10 Lakh) | Upstox V3 Monthly Candles | Yes (Number Input) |
| 7 | *Added Value* | Fundamental Score (0–100) + "Why Performing Well" | Yahoo Finance (`.NS`) | Yes (Min Score Slider) |

---

## 2. UI Wireframe (Streamlit Web Application)

```text
+---------------------------------------------------------------------------------------------------+
|  [SIDEBAR: Scanner Controls]        |  [MAIN WORKSPACE: NSE ATH Momentum & Fundamental Scanner]   |
|                                     |                                                             |
|  1. Data Connection                 |  +----------+ +----------+ +----------+ +----------+ +----+ |
|     (o) Upstox API v3 (Live)        |  | Exchange | | MinPrice | |  Trend   | | ATH Gap  | |Cap | |
|     ( ) Demo Mode (yfinance)        |  | NSE (EQ) | |   ₹20    | | >=SMA 50 | |  0%-20%  | |50M | |
|     [ Upstox Access Token **** ]    |  +----------+ +----------+ +----------+ +----------+ +----+ |
|     [ 🔑 Verify Upstox Token  ]     |                                                             |
|                                     |  ---------------------------------------------------------  |
|  2. NSE Universe                    |  [ KPIs: Matches | Avg Fund Score | Grade A | Closest ATH ] |
|     [ NIFTY 50 / 100 / 150 / Full ] |                                                             |
|     [ Custom Watchlist Text Area  ] |  [ 📥 Download Full Report (.xlsx) ]                        |
|                                     |                                                             |
|  3. Tweakable Screener Filters      |  +-------------------+----------------------+-------------+ |
|     Price >= [ 20.0 ] INR           |  | 📊 Screener Table | 🧠 Why Performing    | 📈 Visual   | |
|     [x] Price >= SMA [ 50 ]         |  +-------------------+----------------------+-------------+ |
|     [x] ATH Above Price: 0%===20%   |  | Symbol | Price | SMA50 | ATH Gap% | MktCap | Score| Grd| |
|     [x] Mkt Cap >= [ 50 ] M INR     |  |--------+-------+-------+----------+--------+------+----| |
|     [x] Price*Vol 1M > [ 1 ] M INR  |  | TRENT  | ...   | ...   | 4.2%     | ...    |  85  | A  | |
|                                     |  | BEL    | ...   | ...   | 6.8%     | ...    |  80  | A  | |
|  4. Fundamental Quality Filter      |  | DIXON  | ...   | ...   | 9.1%     | ...    |  78  | A  | |
|     Min Score: 0 [=====] 90         |  +--------------------------------------------------------+ |
|                                     |                                                             |
|  [ 🚀 RUN SCANNER ]                 |  (Tab 2: Expandable cards with ROE, Rev/EPS Growth, Thesis) |
|                                     |  (Tab 3: Interactive Plotly Scatter: ATH Gap vs Fund Score) |
+---------------------------------------------------------------------------------------------------+
```

---

## 3. End-to-End 2-Stage Funnel Architecture

Why a 2-stage funnel? Upstox API v3 enforces rate limits (**50 req/sec, 500 req/min, 2,000 req/30 min** on historical candles) and does not expose fundamental ratios. Filtering fast first saves both time and API quota.

```text
[NSE Equity Master: assets.upstox.com/.../NSE.json.gz]
                        │
                        ▼
[Upstox V3 Batch LTP: /v3/market-quote/ltp (200 keys/call)]
  └─ Fast Drop: Discard stocks with LTP < Min Price (₹20)
                        │
                        ▼
[Stage 1: Upstox V3 Historical Candles (Parallel, 6 workers)]
  ├─ Call A: /v3/historical-candle/{key}/days/1/{to}/{from}   -> SMA(50), 1M Return
  ├─ Call B: /v3/historical-candle/{key}/months/1/{to}/2000-01-01 -> ATH, Price*Vol(1M)
  └─ Filter: Price >= SMA(50) AND ATH_Gap in [0%, 20%] AND PV_1M > 1M INR
                        │
                        ▼ (Only Technical Survivors!)
[Stage 2: Fundamental Enrichment (yfinance .NS)]
  ├─ Fetch: Market Cap, P/E, Forward P/E, ROE, Rev Growth, EPS Growth, Op Margin, D/E
  ├─ Filter: Market Cap >= 50 M INR AND Fundamental Score >= Min Score
  └─ Synthesize: Score (0-100), Grade (A-D), "Why It's Performing Well" bullet thesis
                        │
                        ▼
[Outputs: Interactive Streamlit Dashboard + Styled 3-Tab .xlsx Workbook]
```

---

## 4. Fundamental Scoring Rubric ("Why It's Performing Well")

Every stock passing Stage 1 is scored out of **100 points**:

- **Earnings Growth YoY (25 pts):** `>= 25%` (25 pts), `>= 12%` (17 pts), `> 0%` (8 pts)
- **Revenue Growth YoY (20 pts):** `>= 20%` (20 pts), `>= 10%` (14 pts), `> 0%` (7 pts)
- **Return on Equity — ROE (20 pts):** `>= 20%` (20 pts), `>= 15%` (14 pts), `>= 10%` (8 pts)
- **Operating Margin (15 pts):** `>= 20%` (15 pts), `>= 12%` (10 pts), `> 0%` (5 pts)
- **Balance Sheet — Debt/Equity (10 pts):** `<= 0.3x` (10 pts), `<= 0.8x` (6 pts)
- **Valuation & Institutions (10 pts):** Forward P/E < Trailing P/E (+5 pts), Institutional Holding >= 15% (+5 pts)

Grades: **A (75–100 High Conviction)** | **B (55–74 Strong)** | **C (35–54 Moderate)** | **D (<35 Technical-Led)**

---

## 5. Excel (.xlsx) Deliverable Structure

The downloadable `.xlsx` workbook contains 3 styled worksheets:
1. `Scan_Results` — Freeze panes, auto-filters, currency/percent formats, green-yellow-red heatmap on `Fund. Score`.
2. `Fundamental_Insights` — Sector, industry, margins, leverage, and wrapped text column explaining *Why It's Performing Well*.
3. `Filter_Settings` — Exact timestamp, universe, and filter thresholds used for auditability.

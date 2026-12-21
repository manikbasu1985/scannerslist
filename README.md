# NSE ATH Momentum & Fundamental Scanner (Upstox API v3 + Streamlit)

A GitHub-deployable **Streamlit Community Cloud (`streamlit.io`)** stock scanner replicating your TradingView NSE momentum filter setup using **Upstox API v3**, enriched with **fundamental catalysts ("Why It's Performing Well")** and **styled `.xlsx` Excel export**.

## Features
- **Upstox API v3 Integration**: Uses `NSE.json.gz`, `/v3/market-quote/ltp`, and `/v3/historical-candle` (Daily + Monthly).
- **Exact Screenshot Filters (All Tweakable in Sidebar)**:
  - Exchange: `NSE` (`NSE_EQ`)
  - `Price ≥ 20 INR`
  - `Price ≥ SMA 50`
  - `High, All Time above Price by 0% to 20%`
  - `Mkt cap ≥ 50 M INR` (₹5 Crore)
  - `Price × vol, 1M > 1 M INR` (₹10 Lakh)
- **Fundamental Engine**: Fetches Market Cap, ROE, Revenue Growth, Earnings Growth, Operating Margin, P/E, Forward P/E, and Debt/Equity via `yfinance` and computes a **0–100 Fundamental Score** + plain-English performance thesis.
- **One-Click `.xlsx` Download**: Multi-tab formatted Excel workbook (`Scan_Results`, `Fundamental_Insights`, `Filter_Settings`).
- **Demo Mode Included**: Test immediately without an Upstox token using the built-in Yahoo Finance fallback.
- **Complete Wireframe & Architecture Doc**: See [`docs/WIREFRAME_AND_ARCHITECTURE.md`](docs/WIREFRAME_AND_ARCHITECTURE.md).

---

## Deploy to Streamlit Community Cloud (`share.streamlit.io`) via GitHub

1. **Create a new GitHub repository** (e.g., `nse-ath-momentum-scanner`) and push all files from this folder to `main`.
2. Go to **[share.streamlit.io](https://share.streamlit.io)** and sign in with GitHub.
3. Click **New app** → select your repository, branch (`main`), and main file path: `app.py`.
4. Before clicking Deploy (or in **App Settings → Secrets**), add your Upstox daily access token:
   ```toml
   UPSTOX_ACCESS_TOKEN = "your_upstox_access_token_here"
   ```
   *(You can also paste the token directly into the sidebar password box at runtime.)*
5. Click **Deploy!**

---

## Run Locally
```bash
pip install -r requirements.txt
streamlit run app.py
```

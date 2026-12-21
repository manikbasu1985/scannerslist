# NSE Dual Momentum Scanner Suite v2 (Light Theme • Pure Equities • Upstox API v3)

Deployable directly to **Streamlit Community Cloud (`share.streamlit.io`)** via GitHub.

### What's New in v2
- **Light Theme** (`base = "light"`, crisp white background & `plotly_white` charts).
- **RSI Momentum Scanner Market Cap Sort**: Toggle between **Ascending** and **Descending** Market Cap order instantly (applied to both the UI table and `.xlsx` export).
- **Pure-Equity Filter**: Automatically excludes ETFs, Mutual Funds, Bonds/NCDs, Sovereign Gold Bonds (SGBs), G-Secs, REITs, and InvITs across both Upstox V3 and Demo Mode.
- **Cleaner UX**: Collapsible API credentials expander and clear 0-match scan feedback.

## Run Locally (Windows PowerShell)
```powershell
py -m pip install -r requirements.txt
py -m streamlit run app.py
```

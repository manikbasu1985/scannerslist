"""
NSE All-Time High Momentum & Fundamental Stock Scanner
Built for Upstox API v3 + Streamlit Community Cloud (GitHub Deploy).
"""

from __future__ import annotations

from datetime import datetime
import pandas as pd
import plotly.express as px
import streamlit as st

from scanner.engine import ScanConfig, run_scan
from scanner.excel_exporter import build_excel_report
from scanner.universes import UNIVERSES
from scanner.upstox_client import UpstoxClient


st.set_page_config(
    page_title="NSE ATH Momentum & Fundamental Scanner",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)


@st.cache_data(ttl=3600 * 6, show_spinner=False)
def load_nse_master() -> pd.DataFrame:
    return UpstoxClient.fetch_nse_equity_master()


def get_default_token() -> str:
    try:
        return st.secrets.get("UPSTOX_ACCESS_TOKEN", "")
    except Exception:
        return ""


# ----------------- SIDEBAR -----------------
with st.sidebar:
    st.title("⚙️ Scanner Controls")

    st.subheader("1. Data Connection")
    data_mode = st.radio(
        "Mode",
        ["Upstox API v3 (Live)", "Demo Mode (yfinance Fallback)"],
        index=0,
        help="Use Upstox API v3 for live NSE quotes & official historical candles. Demo Mode lets you test without a token.",
    )

    upstox_token = ""
    if data_mode == "Upstox API v3 (Live)":
        upstox_token = st.text_input(
            "Upstox Access Token",
            value=get_default_token(),
            type="password",
            help="Set UPSTOX_ACCESS_TOKEN in Streamlit Cloud Secrets or paste today's token here.",
        )
        if st.button("🔑 Verify Upstox Token", use_container_width=True):
            client = UpstoxClient(upstox_token)
            ok, msg = client.validate_token()
            if ok:
                st.success(msg)
            else:
                st.error(msg)

    st.divider()
    st.subheader("2. NSE Universe")
    universe_choice = st.selectbox("Select Stock Universe", list(UNIVERSES.keys()), index=0)

    custom_symbols_text = st.text_area(
        "Optional Custom Symbols (comma-separated)",
        placeholder="e.g., RELIANCE, TRENT, DIXON, HAL, BEL",
        help="Overrides the preset universe if provided.",
    )

    full_nse_limit = 200
    if universe_choice.startswith("Full NSE"):
        full_nse_limit = st.slider(
            "Max NSE Stocks per Run (Rate-Limit Guard)",
            min_value=50,
            max_value=600,
            value=200,
            step=50,
            help="Upstox V3 allows 2,000 historical requests / 30 min (2 calls per stock = ~950 stocks max).",
        )

    st.divider()
    st.subheader("3. Tweakable Screener Filters")
    st.caption("Pre-configured to match your TradingView screenshot:")

    min_price = st.number_input(
        "Price ≥ (INR)", min_value=1.0, max_value=100000.0, value=20.0, step=5.0
    )

    enable_sma = st.checkbox("Price ≥ SMA Filter", value=True)
    sma_period = st.number_input(
        "SMA Period (Days)", min_value=5, max_value=200, value=50, step=5, disabled=not enable_sma
    )

    enable_ath = st.checkbox("All-Time High Proximity Filter", value=True)
    ath_range = st.slider(
        "High, All Time above Price by (%)",
        min_value=0.0,
        max_value=50.0,
        value=(0.0, 20.0),
        step=1.0,
        disabled=not enable_ath,
        help="TradingView formula: ((ATH - Price) / Price) * 100 between Min% and Max%.",
    )

    enable_mkt_cap = st.checkbox("Market Cap Filter", value=True)
    min_mkt_cap_m = st.number_input(
        "Mkt Cap ≥ (Million INR)",
        min_value=0.0,
        max_value=5000000.0,
        value=50.0,
        step=50.0,
        disabled=not enable_mkt_cap,
        help="50 Million INR = ₹5 Crore. 10,000 Million INR = ₹1,000 Crore.",
    )

    enable_pv_1m = st.checkbox("Price × Vol (1M) Filter", value=True)
    min_pv_1m_m = st.number_input(
        "Price × Vol, 1M > (Million INR)",
        min_value=0.0,
        max_value=50000.0,
        value=1.0,
        step=1.0,
        disabled=not enable_pv_1m,
        help="1 Million INR = ₹10 Lakh monthly turnover.",
    )

    st.divider()
    st.subheader("4. Fundamental Quality Filter")
    min_fund_score = st.slider(
        "Min Fundamental Score (0-100)",
        min_value=0,
        max_value=90,
        value=0,
        step=5,
        help="0 shows all technical matches with their fundamental breakdown; raise to 55+ for high-conviction leaders.",
    )

    run_btn = st.button("🚀 Run Scanner", type="primary", use_container_width=True)


# ----------------- MAIN HEADER -----------------
st.title("📈 NSE ATH Momentum & Fundamental Scanner")
st.caption(
    "Upstox API v3 Technical Screener + Fundamental Performance Thesis + One-Click Excel (.xlsx) Export"
)

# Active filter pill summary
pill_cols = st.columns(5)
pill_cols[0].metric("Exchange", "NSE (EQ)")
pill_cols[1].metric("Min Price", f"₹{min_price:,.0f}")
pill_cols[2].metric("Trend", f"Price ≥ SMA {sma_period}" if enable_sma else "Off")
pill_cols[3].metric(
    "ATH Above Price",
    f"{ath_range[0]:.0f}% – {ath_range[1]:.0f}%" if enable_ath else "Off",
)
pill_cols[4].metric(
    "Liquidity & Cap",
    f"Cap ≥ {min_mkt_cap_m:,.0f}M | PV1M > {min_pv_1m_m:,.0f}M",
)

st.divider()

# ----------------- SCAN EXECUTION -----------------
if run_btn:
    if data_mode == "Upstox API v3 (Live)" and not upstox_token.strip():
        st.error(
            "Please enter your **Upstox Access Token** in the sidebar (or configure `UPSTOX_ACCESS_TOKEN` in Streamlit Secrets), "
            "or switch to **Demo Mode (yfinance Fallback)** to preview the scanner."
        )
        st.stop()

    cfg = ScanConfig(
        min_price=float(min_price),
        enable_sma_filter=enable_sma,
        sma_period=int(sma_period),
        enable_ath_filter=enable_ath,
        ath_min_pct=float(ath_range[0]),
        ath_max_pct=float(ath_range[1]),
        enable_mkt_cap_filter=enable_mkt_cap,
        min_mkt_cap_m=float(min_mkt_cap_m),
        enable_pv_1m_filter=enable_pv_1m,
        min_pv_1m_m=float(min_pv_1m_m),
        min_fundamental_score=int(min_fund_score),
    )

    upstox_client = None
    nse_master = None
    if data_mode == "Upstox API v3 (Live)":
        with st.spinner("Loading Upstox NSE Equity Master (NSE.json.gz)..."):
            nse_master = load_nse_master()
        upstox_client = UpstoxClient(upstox_token)

    # Determine symbols list
    if custom_symbols_text.strip():
        symbols = [s.strip().upper() for s in custom_symbols_text.split(",") if s.strip()]
    elif UNIVERSES[universe_choice] is None:
        if nse_master is None:
            with st.spinner("Loading NSE Equity Master..."):
                nse_master = load_nse_master()
        symbols = nse_master["symbol"].head(full_nse_limit).tolist()
    else:
        symbols = UNIVERSES[universe_choice]

    progress_bar = st.progress(0.0, text="Initializing scanner...")

    def _update_progress(pct: float, msg: str):
        progress_bar.progress(min(1.0, max(0.0, pct)), text=msg)

    results_df = run_scan(
        symbols=symbols,
        cfg=cfg,
        upstox_client=upstox_client,
        nse_master_df=nse_master,
        progress_cb=_update_progress,
    )
    progress_bar.empty()

    st.session_state["scan_results"] = results_df
    st.session_state["filter_meta"] = {
        "Timestamp (IST)": datetime.now().strftime("%Y-%m-%d %H:%M IST"),
        "data_mode": data_mode,
        "Universe": "Custom Watchlist" if custom_symbols_text.strip() else universe_choice,
        "Stocks Scanned": len(symbols),
        "Min Price (INR)": min_price,
        "SMA Filter": f"Price >= SMA({sma_period})" if enable_sma else "Disabled",
        "ATH Above Price (%)": f"{ath_range[0]}% to {ath_range[1]}%" if enable_ath else "Disabled",
        "Min Market Cap (M INR)": min_mkt_cap_m if enable_mkt_cap else "Disabled",
        "Min Price x Vol 1M (M INR)": min_pv_1m_m if enable_pv_1m else "Disabled",
        "Min Fundamental Score": min_fund_score,
    }


# ----------------- RESULTS DISPLAY -----------------
results_df: pd.DataFrame = st.session_state.get("scan_results", pd.DataFrame())
filter_meta: dict = st.session_state.get("filter_meta", {})

if results_df is not None and not results_df.empty:
    # KPI Summary Row
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Stocks Matched", f"{len(results_df)}")
    k2.metric("Avg Fundamental Score", f"{results_df['fundamental_score'].mean():.1f} / 100")
    k3.metric("Grade A Leaders", f"{(results_df['fundamental_score'] >= 75).sum()}")
    k4.metric("Closest to ATH", f"{results_df['ath_above_price_pct'].min():.2f}% away")

    # Download Excel button
    xlsx_bytes = build_excel_report(results_df, filter_meta)
    file_ts = datetime.now().strftime("%Y%m%d_%H%M")
    st.download_button(
        label="📥 Download Full Report (.xlsx)",
        data=xlsx_bytes,
        file_name=f"NSE_ATH_Momentum_Scan_{file_ts}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary",
    )

    tab1, tab2, tab3 = st.tabs(
        ["📊 Screener Table", "🧠 Why They're Performing Well", "📈 Visual Map"]
    )

    with tab1:
        display_cols = [
            "Symbol", "sector", "price", "sma", "pct_above_sma",
            "ath", "ath_above_price_pct", "price_vol_1m_m",
            "market_cap_cr", "pe_ratio", "roe_pct",
            "revenue_growth_pct", "earnings_growth_pct",
            "fundamental_score", "fundamental_grade",
        ]
        existing_cols = [c for c in display_cols if c in results_df.columns]
        st.dataframe(
            results_df[existing_cols].rename(
                columns={
                    "sector": "Sector",
                    "price": "Price (₹)",
                    "sma": f"SMA {filter_meta.get('SMA Filter', '50')}",
                    "pct_above_sma": "% > SMA",
                    "ath": "ATH (₹)",
                    "ath_above_price_pct": "ATH Above Price %",
                    "price_vol_1m_m": "PV 1M (M ₹)",
                    "market_cap_cr": "Mkt Cap (₹ Cr)",
                    "pe_ratio": "P/E",
                    "roe_pct": "ROE %",
                    "revenue_growth_pct": "Rev Gr %",
                    "earnings_growth_pct": "EPS Gr %",
                    "fundamental_score": "Fund. Score",
                    "fundamental_grade": "Grade",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )

    with tab2:
        st.subheader("Fundamental Catalyst Breakdown")
        for _, row in results_df.iterrows():
            with st.expander(
                f"**{row['Symbol']}** ({row.get('sector', 'N/A')}) — "
                f"₹{row['price']:,.2f} | ATH +{row['ath_above_price_pct']:.1f}% away | "
                f"Score: **{row['fundamental_score']}/100** ({row['fundamental_grade']})"
            ):
                st.markdown(f"**Why It's Performing Well:** {row['why_performing_well']}")
                c1, c2, c3, c4, c5 = st.columns(5)
                c1.metric("ROE %", f"{row['roe_pct']}%" if pd.notna(row["roe_pct"]) else "N/A")
                c2.metric("Rev Growth", f"{row['revenue_growth_pct']}%" if pd.notna(row["revenue_growth_pct"]) else "N/A")
                c3.metric("EPS Growth", f"{row['earnings_growth_pct']}%" if pd.notna(row["earnings_growth_pct"]) else "N/A")
                c4.metric("Op Margin", f"{row['operating_margin_pct']}%" if pd.notna(row["operating_margin_pct"]) else "N/A")
                c5.metric("Debt/Equity", f"{row['debt_to_equity']}x" if pd.notna(row["debt_to_equity"]) else "N/A")

    with tab3:
        plot_df = results_df.dropna(subset=["ath_above_price_pct", "fundamental_score"]).copy()
        if not plot_df.empty:
            fig = px.scatter(
                plot_df,
                x="ath_above_price_pct",
                y="fundamental_score",
                size="market_cap_cr" if plot_df["market_cap_cr"].notna().all() else None,
                color="sector",
                hover_name="Symbol",
                hover_data=["price", "ath", "roe_pct", "revenue_growth_pct"],
                labels={
                    "ath_above_price_pct": "ATH Above Price (%) — Closer to 0% = Stronger Breakout",
                    "fundamental_score": "Fundamental Strength Score (0-100)",
                },
                title="Breakout Proximity vs. Fundamental Strength",
            )
            fig.update_layout(height=500)
            st.plotly_chart(fig, use_container_width=True)
else:
    st.info(
        "Configure your filters in the sidebar and click **🚀 Run Scanner** to fetch live NSE setups. "
        "Check `docs/WIREFRAME_AND_ARCHITECTURE.md` inside the repository for the full system blueprint."
    )

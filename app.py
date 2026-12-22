"""
NSE Triple Stock Scanner Suite (Upstox API v3 + Streamlit Community Cloud)
  1. Momentum Scan
  2. RSI Momentum Scanner
  3. Bullish Momentum Pivot Scanner
  * Light Theme • Pure NSE Equities Only • Fundamentals + Excel (.xlsx) Export
"""

from __future__ import annotations

from datetime import datetime
import pandas as pd
import plotly.express as px
import streamlit as st

from scanner.engine import (
    MomentumScanConfig,
    PivotScanConfig,
    RsiScanConfig,
    run_momentum_scan,
    run_pivot_scan,
    run_rsi_scan,
    sort_rsi_results,
)
from scanner.excel_exporter import build_excel_report
from scanner.universes import UNIVERSES
from scanner.upstox_client import UpstoxClient


st.set_page_config(
    page_title="NSE Momentum, RSI & Pivot Scanner",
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
    st.title("⚙️ Scanner Suite")

    scanner_choice = st.radio(
        "Select Scanner",
        [
            "Momentum Scan",
            "RSI Momentum Scanner",
            "Bullish Momentum Pivot Scanner",
        ],
        index=0,
    )

    st.divider()
    st.subheader("1. Data Connection")
    data_mode = st.radio(
        "Mode",
        ["Upstox API v3 (Live)", "Demo Mode (yfinance Fallback)"],
        index=0,
    )

    upstox_token = ""
    if data_mode == "Upstox API v3 (Live)":
        saved_token = get_default_token()
        if saved_token:
            st.caption("🟢 Upstox API connected via Secrets")
        with st.expander("🔐 API Credentials", expanded=not bool(saved_token)):
            upstox_token = st.text_input(
                "Upstox Access Token",
                value=saved_token,
                type="password",
                placeholder="Paste daily access token",
            )
            if st.button("🔑 Verify Token", use_container_width=True):
                ok, _ = UpstoxClient(upstox_token).validate_token()
                if ok:
                    st.success("Token verified.")
                else:
                    st.error("Token invalid or expired. Please generate a fresh daily token.")

    st.divider()
    st.subheader("2. NSE Universe (Pure Equities)")
    st.caption("ETFs, Bonds, Mutual Funds, SGBs & REITs are automatically excluded.")
    default_u_idx = 1 if scanner_choice == "RSI Momentum Scanner" else 0
    universe_choice = st.selectbox("Select Stock Universe", list(UNIVERSES.keys()), index=default_u_idx)

    custom_symbols_text = st.text_area(
        "Optional Custom Symbols (comma-separated)",
        placeholder="e.g., RELIANCE, TRENT, DIXON, BEL, KEI",
    )

    full_nse_limit = 200
    if universe_choice.startswith("Full NSE"):
        full_nse_limit = st.slider(
            "Max NSE Stocks per Run (Rate-Limit Guard)",
            min_value=50,
            max_value=500,
            value=150,
            step=50,
        )

    st.divider()
    st.subheader(f"3. {scanner_choice} Filters")

    mkt_cap_sort = "Descending"
    if scanner_choice == "Momentum Scan":
        min_price = st.number_input("Price ≥ (INR)", min_value=1.0, max_value=100000.0, value=20.0, step=5.0)
        enable_sma = st.checkbox("Price ≥ SMA Filter", value=True)
        sma_period = st.number_input("SMA Period (Days)", min_value=5, max_value=200, value=50, step=5, disabled=not enable_sma)
        enable_ath = st.checkbox("All-Time High Proximity Filter", value=True)
        ath_range = st.slider("High, All Time above Price by (%)", 0.0, 50.0, (0.0, 20.0), 1.0, disabled=not enable_ath)
        enable_mkt_cap = st.checkbox("Market Cap Filter", value=True)
        min_mkt_cap_m = st.number_input("Mkt Cap ≥ (Million INR)", min_value=0.0, max_value=5000000.0, value=50.0, step=50.0, disabled=not enable_mkt_cap)
        enable_pv_1m = st.checkbox("Price × Vol (1M) Filter", value=True)
        min_pv_1m_m = st.number_input("Price × Vol, 1M > (Million INR)", min_value=0.0, max_value=50000.0, value=1.0, step=1.0, disabled=not enable_pv_1m)

    elif scanner_choice == "RSI Momentum Scanner":
        rsi_period = st.number_input("RSI Period", min_value=5, max_value=30, value=14, step=1)
        enable_m_rsi = st.checkbox("Monthly RSI Filter", value=True)
        min_m_rsi = st.number_input("Monthly RSI >", min_value=10.0, max_value=90.0, value=60.0, step=1.0, disabled=not enable_m_rsi)
        enable_w_rsi = st.checkbox("Weekly RSI Filter", value=True)
        min_w_rsi = st.number_input("Weekly RSI >", min_value=10.0, max_value=90.0, value=60.0, step=1.0, disabled=not enable_w_rsi)
        enable_d_cross = st.checkbox("Daily RSI 50-Crossover Filter", value=True)
        c_d1, c_d2 = st.columns(2)
        daily_rsi_above = c_d1.number_input("Daily RSI >", min_value=10.0, max_value=90.0, value=50.0, step=1.0, disabled=not enable_d_cross)
        prev_rsi_below = c_d2.number_input("Prev Day <", min_value=10.0, max_value=90.0, value=50.0, step=1.0, disabled=not enable_d_cross)
        enable_vp = st.checkbox("Volume × Price Filter", value=True)
        min_vp_m = st.number_input("Volume × Price > (Million INR)", min_value=0.0, max_value=50000.0, value=1.0, step=1.0, disabled=not enable_vp)

        st.markdown("**Market Cap Filter & Order**")
        enable_cap_band = st.checkbox("Market Cap Band (< Large Cap, > 2,500 Cr)", value=True)
        c_c1, c_c2 = st.columns(2)
        min_cap_cr = c_c1.number_input("Min Cap (₹ Cr)", min_value=0.0, max_value=100000.0, value=2500.0, step=500.0, disabled=not enable_cap_band)
        max_cap_cr = c_c2.number_input("Large Cap Cutoff (₹ Cr)", min_value=5000.0, max_value=500000.0, value=25000.0, step=2500.0, disabled=not enable_cap_band)
        mkt_cap_sort = st.radio("Market Cap Sort Order", ["Descending", "Ascending"], index=0, horizontal=True)

    else:
        st.caption("Standard Floor Pivots: P = (Prev H + Prev L + Prev C) / 3")
        enable_above_m_piv = st.checkbox("a. Price > Monthly Pivot", value=True)
        enable_above_w_piv = st.checkbox("b. Price > Weekly Pivot", value=True)
        enable_rising_m_piv = st.checkbox("c. Prev Monthly Pivot < Curr Monthly Pivot", value=True)
        enable_r_cross = st.checkbox("d. Crossover Monthly R1 / Weekly R1 / Weekly R2", value=True)
        include_retest = st.checkbox(
            "Also include Retest & Bounce setups",
            value=True,
            disabled=not enable_r_cross,
            help="Catches stocks that crossed M-R1 / W-R1 / W-R2 in the last 5 sessions, retested the level, and moved up again.",
        )

    st.divider()
    st.subheader("4. Fundamental Quality Filter")
    min_fund_score = st.slider("Min Fundamental Score (0-100)", 0, 90, 0, 5)

    run_btn = st.button(f"🚀 Run {scanner_choice}", type="primary", use_container_width=True)


# ----------------- MAIN HEADER -----------------
st.title(f"📈 {scanner_choice}")
st.caption(
    "Pure NSE Equities (No ETFs / Bonds / Mutual Funds) • Upstox API v3 • Fundamental Thesis • Excel (.xlsx) Export"
)

if scanner_choice == "Bullish Momentum Pivot Scanner":
    st.info(
        "**Entry Rule Suggestion:** Look for stocks crossing above **Monthly R1**, **Weekly R1**, or **Weekly R2**, "
        "followed by a **retest of that pivot level** and a **bullish move up again**."
    )

pill_cols = st.columns(4 if scanner_choice == "Bullish Momentum Pivot Scanner" else 5)
if scanner_choice == "Momentum Scan":
    pill_cols[0].metric("Exchange", "NSE (Pure EQ)")
    pill_cols[1].metric("Min Price", f"₹{min_price:,.0f}")
    pill_cols[2].metric("Trend", f"Price ≥ SMA {sma_period}" if enable_sma else "Off")
    pill_cols[3].metric("ATH Above Price", f"{ath_range[0]:.0f}% – {ath_range[1]:.0f}%" if enable_ath else "Off")
    pill_cols[4].metric("Cap & Liquidity", f"Cap ≥ {min_mkt_cap_m:,.0f}M | PV1M > {min_pv_1m_m:,.0f}M")
elif scanner_choice == "RSI Momentum Scanner":
    pill_cols[0].metric("Monthly RSI(14)", f"> {min_m_rsi:.0f}" if enable_m_rsi else "Off")
    pill_cols[1].metric("Weekly RSI(14)", f"> {min_w_rsi:.0f}" if enable_w_rsi else "Off")
    pill_cols[2].metric("Daily Crossover", f">{daily_rsi_above:.0f} (Prev <{prev_rsi_below:.0f})" if enable_d_cross else "Off")
    pill_cols[3].metric("Vol × Price", f"> {min_vp_m:,.1f}M INR" if enable_vp else "Off")
    pill_cols[4].metric(f"Mkt Cap ({mkt_cap_sort[:3]})", f"₹{min_cap_cr:,.0f}–{max_cap_cr:,.0f} Cr" if enable_cap_band else "All Caps")
else:
    pill_cols[0].metric("Monthly Trend", "Price > M-Pivot" if enable_above_m_piv else "Off")
    pill_cols[1].metric("Weekly Trend", "Price > W-Pivot" if enable_above_w_piv else "Off")
    pill_cols[2].metric("Pivot Structure", "Prev M-P < Curr M-P" if enable_rising_m_piv else "Off")
    pill_cols[3].metric("Breakout Trigger", "M-R1 / W-R1 / W-R2" if enable_r_cross else "Off")

st.divider()

# ----------------- SCAN EXECUTION -----------------
if run_btn:
    if data_mode == "Upstox API v3 (Live)" and not upstox_token.strip():
        st.error("Please enter your **Upstox Access Token** inside 🔐 API Credentials in the sidebar (or switch to **Demo Mode**).")
        st.stop()

    upstox_client = None
    nse_master = None
    if data_mode == "Upstox API v3 (Live)":
        with st.spinner("Loading Pure-Equity NSE Master..."):
            nse_master = load_nse_master()
        upstox_client = UpstoxClient(upstox_token)

    if custom_symbols_text.strip():
        symbols = [s.strip().upper() for s in custom_symbols_text.split(",") if s.strip()]
    elif UNIVERSES[universe_choice] is None:
        if nse_master is None:
            with st.spinner("Loading Pure-Equity NSE Master..."):
                nse_master = load_nse_master()
        symbols = nse_master["symbol"].head(full_nse_limit).tolist()
    else:
        symbols = UNIVERSES[universe_choice]

    progress_bar = st.progress(0.0, text="Initializing scanner...")

    def _update_progress(pct: float, msg: str):
        progress_bar.progress(min(1.0, max(0.0, pct)), text=msg)

    if scanner_choice == "Momentum Scan":
        cfg = MomentumScanConfig(
            min_price=float(min_price), enable_sma_filter=enable_sma, sma_period=int(sma_period),
            enable_ath_filter=enable_ath, ath_min_pct=float(ath_range[0]), ath_max_pct=float(ath_range[1]),
            enable_mkt_cap_filter=enable_mkt_cap, min_mkt_cap_m=float(min_mkt_cap_m),
            enable_pv_1m_filter=enable_pv_1m, min_pv_1m_m=float(min_pv_1m_m),
            min_fundamental_score=int(min_fund_score),
        )
        results_df = run_momentum_scan(symbols, cfg, upstox_client, nse_master, _update_progress)
        filter_meta = {
            "Scanner": "Momentum Scan", "Timestamp (IST)": datetime.now().strftime("%Y-%m-%d %H:%M IST"),
            "data_mode": data_mode, "Instrument Filter": "Pure NSE Equities Only",
            "Universe": "Custom Watchlist" if custom_symbols_text.strip() else universe_choice,
            "Stocks Scanned": len(symbols), "Min Price (INR)": min_price,
            "SMA Filter": f"Price >= SMA({sma_period})" if enable_sma else "Disabled",
            "ATH Above Price (%)": f"{ath_range[0]}% to {ath_range[1]}%" if enable_ath else "Disabled",
            "Min Market Cap (M INR)": min_mkt_cap_m if enable_mkt_cap else "Disabled",
            "Min Price x Vol 1M (M INR)": min_pv_1m_m if enable_pv_1m else "Disabled",
            "Min Fundamental Score": min_fund_score,
        }
    elif scanner_choice == "RSI Momentum Scanner":
        cfg = RsiScanConfig(
            rsi_period=int(rsi_period), enable_monthly_rsi=enable_m_rsi, min_monthly_rsi=float(min_m_rsi),
            enable_weekly_rsi=enable_w_rsi, min_weekly_rsi=float(min_w_rsi),
            enable_daily_crossover=enable_d_cross, daily_rsi_above=float(daily_rsi_above),
            prev_day_rsi_below=float(prev_rsi_below), enable_vol_price_filter=enable_vp,
            min_vol_price_m=float(min_vp_m), enable_mkt_cap_band=enable_cap_band,
            min_mkt_cap_cr=float(min_cap_cr), max_mkt_cap_cr=float(max_cap_cr),
            mkt_cap_sort=mkt_cap_sort, min_fundamental_score=int(min_fund_score),
        )
        results_df = run_rsi_scan(symbols, cfg, upstox_client, nse_master, _update_progress)
        filter_meta = {
            "Scanner": "RSI Momentum Scanner", "Timestamp (IST)": datetime.now().strftime("%Y-%m-%d %H:%M IST"),
            "data_mode": data_mode, "Instrument Filter": "Pure NSE Equities Only",
            "Universe": "Custom Watchlist" if custom_symbols_text.strip() else universe_choice,
            "Stocks Scanned": len(symbols), "RSI Period": rsi_period,
            "Monthly RSI": f"> {min_m_rsi}" if enable_m_rsi else "Disabled",
            "Weekly RSI": f"> {min_w_rsi}" if enable_w_rsi else "Disabled",
            "Daily RSI Crossover": f"> {daily_rsi_above} & Prev < {prev_rsi_below}" if enable_d_cross else "Disabled",
            "Volume x Price": f"> {min_vp_m} M INR" if enable_vp else "Disabled",
            "Market Cap Band (₹ Cr)": f"{min_cap_cr} to {max_cap_cr} Cr" if enable_cap_band else "Disabled",
            "Market Cap Sort Order": mkt_cap_sort, "Min Fundamental Score": min_fund_score,
        }
    else:
        cfg = PivotScanConfig(
            enable_above_monthly_pivot=enable_above_m_piv,
            enable_above_weekly_pivot=enable_above_w_piv,
            enable_rising_monthly_pivot=enable_rising_m_piv,
            enable_resistance_crossover=enable_r_cross,
            include_retest_bounces=include_retest,
            min_fundamental_score=int(min_fund_score),
        )
        results_df = run_pivot_scan(symbols, cfg, upstox_client, nse_master, _update_progress)
        filter_meta = {
            "Scanner": "Bullish Momentum Pivot Scanner",
            "Timestamp (IST)": datetime.now().strftime("%Y-%m-%d %H:%M IST"),
            "data_mode": data_mode, "Instrument Filter": "Pure NSE Equities Only",
            "Universe": "Custom Watchlist" if custom_symbols_text.strip() else universe_choice,
            "Stocks Scanned": len(symbols),
            "Pivot Formula": "Standard Floor Pivot: P = (Prev H + Prev L + Prev C) / 3",
            "Price > Monthly Pivot": enable_above_m_piv,
            "Price > Weekly Pivot": enable_above_w_piv,
            "Prev Monthly Pivot < Curr Monthly Pivot": enable_rising_m_piv,
            "Crossover M-R1 / W-R1 / W-R2": enable_r_cross,
            "Include Retest Bounces": include_retest,
            "Min Fundamental Score": min_fund_score,
        }

    progress_bar.empty()
    st.session_state["scan_results"] = results_df
    st.session_state["filter_meta"] = filter_meta
    st.session_state["active_scanner"] = scanner_choice
    st.session_state["scan_completed"] = True


# ----------------- RESULTS DISPLAY -----------------
results_df: pd.DataFrame = st.session_state.get("scan_results", pd.DataFrame())
filter_meta: dict = st.session_state.get("filter_meta", {})
active_scanner: str = st.session_state.get("active_scanner", scanner_choice)

if results_df is not None and not results_df.empty and active_scanner == scanner_choice:
    if active_scanner == "RSI Momentum Scanner":
        results_df = sort_rsi_results(results_df, mkt_cap_sort)
        filter_meta = {**filter_meta, "Market Cap Sort Order": mkt_cap_sort}

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Stocks Matched", f"{len(results_df)}")
    k2.metric("Avg Fundamental Score", f"{results_df['fundamental_score'].mean():.1f} / 100")
    k3.metric("Grade A Leaders", f"{(results_df['fundamental_score'] >= 75).sum()}")
    if active_scanner == "Momentum Scan":
        k4.metric("Closest to ATH", f"{results_df['ath_above_price_pct'].min():.2f}% away")
    elif active_scanner == "RSI Momentum Scanner":
        k4.metric("Highest Daily RSI", f"{results_df['daily_rsi'].max():.1f}")
    else:
        k4.metric("Retest Bounces Active", f"{int(results_df['has_retest_bounce'].sum())}")

    xlsx_bytes = build_excel_report(results_df, filter_meta, scanner_type=active_scanner)
    file_ts = datetime.now().strftime("%Y%m%d_%H%M")
    safe_name = active_scanner.replace(" ", "_")
    st.download_button(
        label=f"📥 Download {active_scanner} Report (.xlsx)",
        data=xlsx_bytes,
        file_name=f"NSE_{safe_name}_{file_ts}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary",
    )

    tab1, tab2, tab3 = st.tabs(["📊 Screener Table", "🧠 Entry & Fundamental Breakdown", "📈 Visual Map"])

    with tab1:
        if active_scanner == "Momentum Scan":
            cols = [
                "Symbol", "sector", "price", "sma", "pct_above_sma", "ath",
                "ath_above_price_pct", "price_vol_1m_m", "market_cap_cr",
                "pe_ratio", "roe_pct", "revenue_growth_pct", "earnings_growth_pct",
                "fundamental_score", "fundamental_grade",
            ]
        elif active_scanner == "RSI Momentum Scanner":
            cols = [
                "Symbol", "sector", "market_cap_cr", "price", "monthly_rsi", "weekly_rsi",
                "daily_rsi", "prev_day_rsi", "vol_price_m",
                "pe_ratio", "roe_pct", "revenue_growth_pct", "earnings_growth_pct",
                "fundamental_score", "fundamental_grade",
            ]
        else:
            cols = [
                "Symbol", "sector", "price", "setup_stage", "crossover_signal",
                "prev_monthly_pivot", "monthly_pivot", "monthly_r1",
                "weekly_pivot", "weekly_r1", "weekly_r2",
                "market_cap_cr", "roe_pct", "fundamental_score", "fundamental_grade",
            ]
        st.dataframe(results_df[[c for c in cols if c in results_df.columns]], use_container_width=True, hide_index=True)

    with tab2:
        st.subheader("Fundamental Catalyst & Entry Breakdown")
        for _, row in results_df.iterrows():
            if active_scanner == "Momentum Scan":
                subtitle = f"ATH +{row['ath_above_price_pct']:.1f}% away"
            elif active_scanner == "RSI Momentum Scanner":
                subtitle = f"Mkt Cap ₹{row['market_cap_cr']:,.0f} Cr | M-RSI {row['monthly_rsi']} | W-RSI {row['weekly_rsi']} | D-RSI {row['prev_day_rsi']}→{row['daily_rsi']}"
            else:
                subtitle = f"{row['setup_stage']} | {row['crossover_signal']}"

            with st.expander(
                f"**{row['Symbol']}** ({row.get('sector', 'N/A')}) — ₹{row['price']:,.2f} | {subtitle} | "
                f"Score: **{row['fundamental_score']}/100** ({row['fundamental_grade']})"
            ):
                if active_scanner == "Bullish Momentum Pivot Scanner":
                    st.success(f"**Entry Suggestion:** {row['entry_suggestion']}")
                st.markdown(f"**Why It's Performing Well:** {row['why_performing_well']}")
                c1, c2, c3, c4, c5 = st.columns(5)
                c1.metric("ROE %", f"{row['roe_pct']}%" if pd.notna(row["roe_pct"]) else "N/A")
                c2.metric("Rev Growth", f"{row['revenue_growth_pct']}%" if pd.notna(row["revenue_growth_pct"]) else "N/A")
                c3.metric("EPS Growth", f"{row['earnings_growth_pct']}%" if pd.notna(row["earnings_growth_pct"]) else "N/A")
                c4.metric("Op Margin", f"{row['operating_margin_pct']}%" if pd.notna(row["operating_margin_pct"]) else "N/A")
                c5.metric("Debt/Equity", f"{row['debt_to_equity']}x" if pd.notna(row["debt_to_equity"]) else "N/A")

    with tab3:
        if active_scanner == "Momentum Scan":
            x_col, x_label, title = "ath_above_price_pct", "ATH Above Price (%)", "Breakout Proximity vs. Fundamental Strength"
        elif active_scanner == "RSI Momentum Scanner":
            x_col, x_label, title = "weekly_rsi", "Weekly RSI (14)", "Weekly RSI Momentum vs. Fundamental Strength"
        else:
            x_col, x_label, title = "ret_1m_pct", "1-Month Price Momentum (%)", "Pivot Breakout Momentum vs. Fundamental Strength"

        plot_df = results_df.dropna(subset=[x_col, "fundamental_score"]).copy()
        if not plot_df.empty:
            fig = px.scatter(
                plot_df, x=x_col, y="fundamental_score",
                size="market_cap_cr" if plot_df["market_cap_cr"].notna().all() else None,
                color="sector", hover_name="Symbol", template="plotly_white",
                labels={x_col: x_label, "fundamental_score": "Fundamental Strength Score (0-100)"},
                title=title,
            )
            fig.update_layout(height=500)
            st.plotly_chart(fig, use_container_width=True)
elif st.session_state.get("scan_completed") and active_scanner == scanner_choice:
    st.warning(
        f"**{active_scanner} completed** ({filter_meta.get('Stocks Scanned', 0)} stocks scanned) — "
        "**0 stocks matched** all active filters today. "
        "Try relaxing the crossover condition or switching to a larger NSE universe."
    )
else:
    st.info(f"Configure your **{scanner_choice}** filters in the sidebar and click **🚀 Run {scanner_choice}**.")

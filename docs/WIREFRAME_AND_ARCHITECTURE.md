# Wireframe & System Architecture (v3 — Triple NSE Scanner Suite)

Includes three pure-equity NSE scanners powered by **Upstox API v3** and **Yahoo Finance fundamentals** in a light-themed Streamlit Community Cloud app.

## 1. Bullish Momentum Pivot Scanner (New in v3)
- **Standard Floor Pivot Formula (using completed prior Month / Week H, L, C):**
  - `P = (Prev_H + Prev_L + Prev_C) / 3`
  - `R1 = (2 * P) - Prev_L`
  - `R2 = P + (Prev_H - Prev_L)`
- **Rules:**
  1. `Price > Current Monthly Pivot`
  2. `Price > Current Weekly Pivot`
  3. `Previous Monthly Pivot < Current Monthly Pivot` (ascending monthly pivot structure)
  4. `Price crosses above Monthly R1 OR Weekly R1 OR Weekly R2` (plus optional **Retest & Bounce** detection within 1.5% of the broken pivot level over the last 5 sessions)
- **Entry Suggestion:** Displayed per stock in both the UI and Excel export, highlighting fresh breakouts (wait for retest) vs. active retest bounces.

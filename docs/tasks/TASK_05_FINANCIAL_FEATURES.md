# TASK 05 — Phase 2A: Leak-Free Financial Feature Table (1h)

## 1. Objective
Build a deterministic, 100% offline feature engineering module (`src/features/build_financial_features.py`) that computes lagged OHLCV market features from `data/processed/sol_ohlcv_1h.csv` and aligns them strictly at or before each contract's `eventStartTime` in `data/processed/sol_polymarket_1h_baseline.csv`.

Output a verified, model-ready table at `data/processed/sol_1h_financial_features.csv` to serve as the fixed financial control feature set for `TASK_06` (baseline modeling & Brier Score lock).

---

## 2. Guardrails & Non-Negotiable Invariants
* **Do Not Touch Phase 1A Artifacts:** Never modify `data/raw/*`, `data/processed/sol_ohlcv_1h.csv`, `data/processed/sol_polymarket_1h_baseline.csv`, `data/processed/sol_polymarket_24h_baseline.csv`, or existing entries in `data/CHECKSUMS.sha256`.
* **Zero Look-Ahead:** Every rolling feature must be computed purely on `sol_ohlcv_1h.csv` ordered by candle `close_time`, then joined to `sol_polymarket_1h_baseline.csv` via backward `pandas.merge_asof` requiring `candle_close_time <= eventStartTime` with `time_gap_seconds == 0` asserted on every row.
* **No Banned Features:** Import `BANNED_FEATURE_COLS` from `src/utils/polymarket.py`. Assert `set(FINANCIAL_FEATURE_COLS).isdisjoint(BANNED_FEATURE_COLS)`. Do **not** include `audit_lifetime_market_volume` or `endDate` in the output feature table.
* **Preserve All Regimes Intact:** Output all **8,738** rows (8,408 `binance` + 330 `chainlink_twap60`) with `settlement_oracle` preserved so downstream modeling can train on `binance` and run separate diagnostics on `chainlink_twap60`.
* **Zero NaNs / Infs:** Because `sol_ohlcv_1h.csv` includes a 14-day (336h+) pre-window lead-in, capping maximum lookback at **168h (7 days)** guarantees zero NaN values on all 8,738 target rows. Assert zero NaNs and zero infinities across all `FINANCIAL_FEATURE_COLS`.
* **Atomic & Deterministic Writes:** Write `data/processed/sol_1h_financial_features.csv` via atomic temp-file replace. Re-running the script must produce byte-identical output.
* **No New Dependencies Required:** Implement using the existing runtime stack (`pandas`, `numpy`).

---

## 3. Input Inspection & Output Schema
Before coding, inspect the exact column headers of `data/processed/sol_ohlcv_1h.csv` and `data/processed/sol_polymarket_1h_baseline.csv` so all column references match the locked Phase 1A schemas.

### Output File: `data/processed/sol_1h_financial_features.csv`
1. **Key / Target / Regime Columns (Not Features):**
   * Primary identifier column(s) from `sol_polymarket_1h_baseline.csv` (e.g., `market_id` / `event_id` — preserve exact identifier columns needed for 1:1 joins later)
   * `eventStartTime` (UTC ISO-8601, sorted strictly ascending)
   * `settlement_oracle` (`binance` | `chainlink_twap60`)
   * `outcome_up` (`0` | `1`)
2. **Feature Columns (Exported as `FINANCIAL_FEATURE_COLS`, all prefixed `fin_`):**
   Compute exclusively from closed OHLCV candles (`open`, `high`, `low`, `close`, `volume` — plus any verified candle columns if clearly helpful, keeping the set compact and stationary):
   * **Multi-Horizon Log Returns:** `fin_ret_1h`, `fin_ret_3h`, `fin_ret_6h`, `fin_ret_12h`, `fin_ret_24h`, `fin_ret_72h`, `fin_ret_168h`
     * Formula: $\ln(\text{close}_t / \text{close}_{t-k})$
   * **Latest Closed Candle Structure (1h):**
     * `fin_prev_body_ratio`: $(\text{close} - \text{open}) / (\text{high} - \text{low} + \epsilon)$
     * `fin_prev_range_pct`: $(\text{high} - \text{low}) / (\text{open} + \epsilon)$
     * `fin_prev_upper_wick_ratio`: $(\text{high} - \max(\text{open}, \text{close})) / (\text{high} - \text{low} + \epsilon)$
     * `fin_prev_lower_wick_ratio`: $(\min(\text{open}, \text{close}) - \text{low}) / (\text{high} - \text{low} + \epsilon)$
   * **Realized Volatility & Regime:**
     * `fin_vol_6h`, `fin_vol_24h`, `fin_vol_168h`: rolling std of `fin_ret_1h` (using `ddof=1`)
     * `fin_vol_ratio_6h_168h`: `fin_vol_6h / (fin_vol_168h + eps)`
     * `fin_parkinson_vol_24h`: $\sqrt{\frac{1}{4 \ln 2} \cdot \text{mean}_{24h}\left(\ln(\text{high}/\text{low})^2\right)}$
   * **Trend & Mean-Reversion Position:**
     * `fin_dist_sma_24h`: $(\text{close} - \text{SMA}_{24h}) / (\text{SMA}_{24h} + \epsilon)$
     * `fin_dist_sma_168h`: $(\text{close} - \text{SMA}_{168h}) / (\text{SMA}_{168h} + \epsilon)$
     * `fin_rsi_14h`: 14-hour Wilder/EMA RSI bounded in $[0, 100]$
     * `fin_up_frac_6h`, `fin_up_frac_24h`: rolling fraction of candles with `close >= open`
   * **Volume & Participation Dynamics (Stationary Ratios/Z-Scores):**
     * `fin_vol_zscore_24h`: rolling 24h z-score of $\ln(1 + \text{volume})$
     * `fin_vol_ratio_1h_24h`: $\text{volume} / (\text{SMA}_{24h}(\text{volume}) + \epsilon)$
     * `fin_vol_ratio_6h_168h`: $\text{SMA}_{6h}(\text{volume}) / (\text{SMA}_{168h}(\text{volume}) + \epsilon)$
     * `fin_signed_vol_pressure_1h`: $\text{sign}(\text{fin\_ret\_1h}) \times \text{fin\_vol\_ratio\_1h\_24h}$
   * **Cyclical Time Encoding (Evaluated at `eventStartTime` in UTC — known at decision time):**
     * `fin_hour_sin`, `fin_hour_cos` (period = 24)
     * `fin_dow_sin`, `fin_dow_cos` (period = 7)

Use a small constant `EPS = 1e-12` to guard against division by zero on flat candles.

---

## 4. Deliverables
1. **`src/features/build_financial_features.py`**
   * Clean, modular functions: `compute_ohlcv_features(ohlcv_df)` and `build_financial_feature_table(ohlcv_df, baseline_df)` so unit tests can call them directly on synthetic DataFrames without touching disk.
   * Export `FINANCIAL_FEATURE_COLS` (tuple/list of exact feature names).
   * CLI entry point: `python -m src.features.build_financial_features`.
   * Sanity check on join: assert the matched candle's `close` equals `prev_close` in `sol_polymarket_1h_baseline.csv` (within floating-point tolerance `1e-9`) and `time_gap_seconds == 0` for every row.
   * Print a concise verification summary (row counts by regime, feature count, NaN/Inf count, date range).
2. **`tests/unit/test_financial_features.py`**
   * **`@pytest.mark.synthetic` (offline, no files in `data/`):**
     * **Future-Perturbation Anti-Leakage Test:** Build a synthetic 250-hour OHLCV frame + contract at hour $T$. Compute features. Then massively mutate all OHLCV values at hours $> T$ (e.g., 10x price/volume spike) and re-run. Assert all `FINANCIAL_FEATURE_COLS` at hour $T$ are bit-for-bit identical.
     * Banned feature exclusion test (`BANNED_FEATURE_COLS` never appear in `FINANCIAL_FEATURE_COLS` or output columns except `outcome_up` as target).
     * Flat-candle / zero-volume numerical stability test (no `NaN` or `inf`).
     * Determinism test (two runs return identical DataFrames).
   * **`@pytest.mark.data` (runs against generated `data/processed/sol_1h_financial_features.csv`, skips cleanly if absent):**
     * Exact row count == `8,738`; regime split == `8,408 binance` / `330 chainlink_twap60`.
     * Zero `NaN`, zero `inf` across all columns.
     * Strictly ascending `eventStartTime`, 1:1 match with `sol_polymarket_1h_baseline.csv`.
     * Verify `audit_lifetime_market_volume` and `endDate` are absent from the file.
     * Sanity bounds check (e.g., `fin_rsi_14h` in `[0, 100]`, `fin_prev_body_ratio` in `[-1, 1]`, `fin_up_frac_*` in `[0, 1]`, `fin_hour_sin/cos` in `[-1, 1]`).

---

## 5. Verification Checklist (Must Pass Before Completion)
1. Run `python -m src.features.build_financial_features` — succeeds cleanly and writes `data/processed/sol_1h_financial_features.csv`.
2. Run `pytest` — all 61 existing Phase 1A tests AND all new `test_financial_features.py` tests pass.
3. Run `shasum -a 256 -c data/CHECKSUMS.sha256` — confirms all 6 Phase 1A files remain untouched and byte-identical.
4. Do **not** commit automatically; stop and report the verification summary for Architect review.
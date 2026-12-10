# TASK 12 — Phase 3: Final 4-Way Showdown, Statistical Audit & Research Report

## 1. Objective
Execute the pre-registered out-of-sample empirical test of the core research hypothesis: **Does Solana smart-money psycholinguistic state (`LIWC-22` + `CryptoBERT`) improve 1-hour SOL Up/Down probability forecasts over the locked Track A price-only control benchmark (`0.25012` Test Brier score)?**

Build a deterministic, leak-free evaluation harness (`src/modeling/evaluate_ablation.py`) that runs a **4-way primary ablation** on the exact locked chronological split (`configs/benchmark_split.json`), applies formal paired statistical significance tests, runs a pre-registered **secondary volatility ablation** (testing whether psychology adds incremental power for next-hour realized volatility above financial volatility features), and writes the publication-grade final report (`reports/final_showdown_report.md`) plus clean diagnostic figures (`reports/figures/`).

---

## 2. Non-Negotiable Anti-Leakage & One-Shot Test Rules
* **Do Not Modify Locked Artifacts:** Never edit `data/raw/*`, `data/CHECKSUMS.sha256`, `data/processed/sol_1h_financial_features.csv`, `data/processed/x_psychology_features.csv`, `data/processed/control_test_predictions.csv`, or `configs/benchmark_split.json`.
* **Exact Split & Control Alignment:**
  * Join `sol_1h_financial_features.csv` and `x_psychology_features.csv` strictly 1-to-1 on `eventStartTime`, asserting exact row count (`8,738`) and identical `regime` and `split` columns.
  * Assert that the `binance` `test` split predictions in `data/processed/control_test_predictions.csv` reproduce the locked Track A control Brier score (**`0.25012`** within `1e-5`) before evaluating any Track B model.
* **Strict Fit-on-Train Preprocessing (Inside `sklearn.pipeline.Pipeline`):**
  * Median imputation (`SimpleImputer(strategy="median")`) and standardization (`StandardScaler()`) MUST be fit strictly on `train`—never across `train + val` or the full dataset.
  * Address collinearity discovered in `TASK_11` (`cb_net_author_eq_1h` vs. `cb_net_shock_1h_24h` at `r = 0.97`) strictly via regularization (L2 / ElasticNet / shallow regularized trees), never by post-hoc feature cherry-picking on `val` or `test`.
* **One-Shot Held-Out Test Set Discipline:**
  * All model family selection, hyperparameter tuning, and probability calibration (Platt/sigmoid vs. none, fit strictly on `val` or inner time-series CV on `train`—never touching `test`) MUST be locked using **strictly `train` and `val`**.
  * Refit the locked winning configuration for each track using the exact same protocol used in Track A (documenting clearly whether final test predictions are fit on `train` or `train + val`—and matching Track A's exact protocol so the comparison against `0.25012` is apples-to-apples!).
  * Evaluate the locked `binance` `test` split (`1,683` hours) **one single time**. Never re-tune, drop features, or change hyperparameters after seeing `test` Brier scores.
* **Quarantined Out-of-Regime Check (`chainlink_twap60`):**
  * Evaluate the locked Track A and Track B models on the 330-row `chainlink_twap60` slice strictly as an exploratory post-regime diagnostic (never mixed into primary `binance` metrics).

---

## 3. Pre-Registered Experimental Design

### A. Primary Showdown — 1-Hour Direction (`outcome_up`, Primary Metric: Brier Score)
Run the exact same pre-registered model families and compact hyperparameter grid across **4 feature tracks**:
1. **Track A — Control (Price Only):** 29 locked financial features (anchored to `control_test_predictions.csv`, Test Brier = **0.25012**).
2. **Track B1 — Price + Validated Psychology:** 29 financial + 11 `liwc_*` + 4 `act_*` features (44 features).
3. **Track B2 — Price + Crypto NLP:** 29 financial + 8 `cb_*` + 4 `act_*` features (41 features).
4. **Track B3 — Full Hybrid:** 29 financial + all 23 psychology/activity features (`liwc_*` + `cb_*` + `act_*`, 52 features).
*(Also run an auxiliary **Track B0 — Psychology Only (23 features)** purely for diagnostic completeness in the appendix table, not as the primary trading competitor.)*

**Compact Pre-Registered Model Grid (No Sprawling Search):**
* Match Track A's exact model families (inspect `src/modeling/` from Track A first to preserve exact parity) and include at minimum:
  1. **L2 Regularized Logistic Regression:** `C in [0.001, 0.01, 0.05, 0.1, 0.5, 1.0]`
  2. **ElasticNet Logistic Regression** (handles the `0.97` CryptoBERT collinearity cleanly): `C in [0.01, 0.1, 0.5]`, `l1_ratio in [0.2, 0.5]`
  3. **Shallow Regularized Gradient Boosted Trees** (`HistGradientBoostingClassifier` or `LightGBM` matching Track A): constrained depth (`max_depth in [2, 3]`), strong L2 leaf regularization, `min_samples_leaf in [50, 100]`, fixed `random_state=42`.
* Select the single best `(model_family, hyperparams)` per track strictly by lowest **`val` Brier score**. Record every `val` candidate score transparently in the report.

**Metrics Reported for Each Track on `val`, `test` (`binance`), and `chainlink_twap60`:**
* **Brier Score** (primary), **Brier Skill Score** vs. naive `train` base rate, **Log Loss**, **ROC-AUC**, **Accuracy**, **Expected Calibration Error (ECE, 10 bins)**, and **Probability Spread** (`std(p_hat)` — confirming the model isn't just collapsing to a constant `0.50`).

### B. Formal Statistical Significance Tests on Held-Out `test` (Each Track B vs. Locked Track A Control)
For every Track B (`B1`, `B2`, `B3`) vs. locked Track A (`control_test_predictions.csv`), compute the per-hour Brier loss differential `d_t = (y_t - p_B,t)^2 - (y_t - p_A,t)^2` (negative `d_t` favors Track B):
1. **Harvey–Leybourne–Newbold (HLN) Modified Diebold–Mariano Test** (`h = 1`, Student-$t$ reference with `n - 1` df) — reporting both one-sided ($H_1: \text{Track B} < \text{Track A}$) and two-sided $p$-values.
2. **Clark–West Nested-Model Adjustment** (specifically for nested comparisons where Track A is a subset of Track B, correcting the downward bias of standard DM under a true null).
3. **Moving-Block Bootstrap 95% Confidence Interval** on $\Delta\text{Brier} = \text{Brier}_B - \text{Brier}_A$ (2,000 resamples, block length `24` hours to preserve intraday autocorrelation, fixed seed `42`).
4. **Multiple-Testing Transparency:** Report Bonferroni / Holm-adjusted $p$-values across the 3 primary Track B comparisons (`B1`, `B2`, `B3`).
5. **Pre-Registered Decision Threshold:** Declare a **Verified Directional Edge** if and only if a Track B beats `0.25012` on `test` with one-sided Holm-adjusted $p < 0.05$ AND a 95% block-bootstrap CI strictly below `0`. Otherwise, report an honest **Null / Unverified Directional Result**.

### C. Pre-Registered Secondary Ablation — 1-Hour Realized Volatility (`|target_return|`)
Motivated directly by the `TASK_11` train-only audit (`r ≈ +0.11` for insider activity and `+0.052` for LIWC anxiety with target-hour volatility):
* Fit regularized Ridge regression (`alpha in [1.0, 10.0, 100.0, 1000.0]`, selected strictly on `val` MSE/R²) predicting next-hour realized volatility (`|log(close_end / close_start)|` or exact target-hour absolute return from `sol_1h_financial_features.csv`) using:
  * **Vol-A (Price/Vol Only):** 29 financial features
  * **Vol-B (Price/Vol + Psychology/Activity):** 29 financial + 23 psychology/activity features
* Report held-out `test` $R^2$, RMSE, MAE, and HLN-DM test on squared volatility prediction errors—answering whether insider psychology predicts *market turbulence* even if 1-hour *direction* is near-efficient.

### D. Practical Polymarket Economics Sanity Check (Honest Framing)
* Using the winning Track B's held-out `test` probabilities, compute:
  * Calibration curve & decile hit-rate table (checking whether extreme-confidence deciles—e.g., `|p_hat - 0.5| > 0.05`—outperform).
  * Break-even fee/spread threshold analysis: explicitly compare any observed directional accuracy/edge against realistic 2026 Polymarket CLOB execution costs (spread + dynamic taker fees up to ~1.8% at $0.50 on Global / 0.30% on US, vs. 0% maker limit orders), clearly stating that Draft 1 does not simulate live order-book fills.

---

## 4. Artifacts Generated (Atomic & Deterministic)
1. `src/modeling/evaluate_ablation.py` (CLI: `python -m src.modeling.evaluate_ablation`, deterministic seed `42`, zero network calls).
2. `data/processed/ablation_test_predictions.csv` (aligned `eventStartTime`, `outcome_up`, `p_track_a`, `p_track_b1`, `p_track_b2`, `p_track_b3`, `p_track_b0` for `test` and `chainlink_twap60`).
3. `reports/final_showdown_report.md` — clean, executive-ready research report containing:
   * Verdict banner (honest pass/null against `0.25012`).
   * Primary 4-way ablation table (`val`, `test`, `chainlink`) + full statistical significance table (HLN-DM, Clark–West, block-bootstrap 95% CI, Holm-adjusted $p$).
   * Feature importance / standardized coefficient table for the winning Track B (highlighting top `liwc_*`, `cb_*`, and `act_*` contributors).
   * Secondary volatility ablation table (`Vol-A` vs. `Vol-B`).
   * Calibration & Polymarket execution economics section.
   * Complete methodological disclosures (static Dec 2026 follow-graph selection look-ahead, `batch_09_chunk_013` 4-day quiet spell in `train`, CryptoBERT StockTwits bullish prior, LIWC-22 non-commercial academic license, no live CLOB order-book simulation).
4. `reports/figures/` (3–4 clean publication-ready PNGs via `matplotlib`, zero interactive GUI popups using `Agg` backend):
   * `ablation_brier_comparison.png` (Test Brier scores + 95% block-bootstrap CIs vs. `0.25012` reference line).
   * `calibration_reliability.png` (Reliability curves for Track A vs. best Track B on `test`).
   * `cumulative_brier_diff.png` (Cumulative Brier loss difference `Track A - Best Track B` over the `test` timeline to show whether any gain is steady or driven by a single week).
   * `top_feature_effects.png` (Top standardized coefficients / permutation importances across financial, LIWC-22, CryptoBERT, and activity namespaces).

---

## 5. Unit Tests (`tests/unit/test_evaluate_ablation.py`)
* **`@pytest.mark.synthetic`:**
  * **Zero Test-Leakage Test:** Verify that mutating `test` features/targets has zero effect on fitted imputer medians, scaler means/stds, or selected hyperparameters.
  * **HLN-DM & Clark–West Exactness Test:** Verify that on synthetic predictions where Model B strictly beats Model A, $\Delta\text{Brier} < 0$ and one-sided $p < 0.01$; on identical predictions, $\Delta\text{Brier} = 0$ and $p = 1.0$; verify block-bootstrap reproducibility under fixed seed `42`.
  * **Determinism Test:** Two consecutive runs on synthetic data produce byte-identical prediction CSVs and metric summaries.
* **`@pytest.mark.data` (skips cleanly if outputs absent):**
  * Asserts `ablation_test_predictions.csv` aligns 1-to-1 with `control_test_predictions.csv` on `binance` `test` (`1,683` rows) and reproduces `0.25012 ± 1e-5` for Track A.
  * Asserts all predicted probabilities are strictly in `(0, 1)` with zero `NaN`/`inf`.
  * Asserts all expected report and PNG figure files exist and are non-empty.

---

## 6. Verification Checklist
1. Inspect existing Track A modeling script(s) first so `TASK_12` matches Track A's exact train/refit protocol and target definitions cleanly.
2. Implement `src/modeling/evaluate_ablation.py` and `tests/unit/test_evaluate_ablation.py`; pass all synthetic tests before running the showdown.
3. Run `python -m src.modeling.evaluate_ablation` twice to verify deterministic output (check identical SHA-256 of `ablation_test_predictions.csv` and `final_showdown_report.md`).
4. Run `pytest` — all 175 existing tests PLUS all new `TASK_12` tests pass with 0 failures and 0 skipped.
5. Run `shasum -a 256 -c data/CHECKSUMS.sha256` — all 6 Phase 1A files remain `OK`.
6. Update `README.md` and `docs/ARCHITECTURE.md` with the final Draft 1 results; do **not** commit automatically. Paste the primary 4-way showdown table, statistical significance table, and volatility ablation table for Architect review.
# TASK 06 — Phase 3A/4A: Financial Control Benchmark & Brier Score Lock

## 1. Objective
Build the chronological evaluation harness (`src/evaluation/metrics.py`) and financial-only baseline modeling pipeline (`src/models/train_financial_control.py`) on `data/processed/sol_1h_financial_features.csv`.

Train and evaluate purely financial probability models on the **8,408 `binance`-regime** 1h contracts using strict chronological splits, lock the out-of-sample control **Brier Score** and **Brier Skill Score (BSS)**, save per-row test predictions for future Diebold-Mariano testing against the Alpha model, and run a separate post-hoc diagnostic on the **330 `chainlink_twap60`** contracts.

---

## 2. Guardrails & Non-Negotiable Invariants
* **Do Not Touch Phase 1A or TASK_05 Data Artifacts:** Never modify `data/raw/*`, `data/CHECKSUMS.sha256`, or any Phase 1A / `TASK_05` CSVs.
* **Single Source of Truth for Features:** Import `FINANCIAL_FEATURE_COLS` directly from `src/features/build_financial_features.py` and `BANNED_FEATURE_COLS` from `src/utils/polymarket.py`. Assert `set(FINANCIAL_FEATURE_COLS).isdisjoint(BANNED_FEATURE_COLS)`. Never feed IDs, timestamps, `settlement_oracle`, or `outcome_up` as model inputs.
* **Strict Chronological Splits Only (Zero Random Splits):**
  * Filter to `settlement_oracle == "binance"` (**8,408** rows), sorted strictly ascending by `eventStartTime`.
  * Slice deterministically into **60% Train / 20% Validation / 20% Test** by chronological index (`n_train = int(0.60 * n)`, `n_val = int(0.20 * n)`, remainder in `Test`).
  * Assert `max(train.eventStartTime) < min(val.eventStartTime)` and `max(val.eventStartTime) < min(test.eventStartTime)` with zero timestamp overlap.
* **Zero Preprocessing Leakage:** All scalers, feature transformations, hyperparameter choices, and probability calibrators must be fit **strictly on Train** (or **Validation** for post-hoc calibration only). Never touch the Test split during training, feature scaling, tuning, or model selection.
* **Oracle Regime Separation:** Never pool `binance` and `chainlink_twap60` rows. Evaluate the locked winning control model on the 330 `chainlink_twap60` rows **separately** and report it strictly as a regime-shift diagnostic.
* **Reproducibility:** Fix `RANDOM_SEED = 42` across all models. Re-running the pipeline must produce identical metrics and predictions.

---

## 3. Dependencies
* Install and pin `scikit-learn` and `scipy` in `requirements.txt` (both support Python 3.13 cleanly).
* Also attempt to install and pin `lightgbm` (supports Python 3.13 on macOS ARM64/x86_64). **macOS OpenMP Fallback Rule:** If importing `lightgbm` fails at runtime due to missing system `libomp`, fall back cleanly to `sklearn.ensemble.HistGradientBoostingClassifier` (documenting which backend was used in the report and code) rather than blocking execution.

---

## 4. Deliverables

### A. Evaluation Metrics Module (`src/evaluation/metrics.py`)
Implement clean, reusable statistical functions that Phase 4 (Alpha vs. Control) will also import:
* `brier_score(y_true, p_pred) -> float`: $\frac{1}{N}\sum_{i=1}^N (p_i - y_i)^2$. Assert `p_pred` in $[0, 1]$ and `y_true` in $\{0, 1\}$.
* `brier_skill_score(y_true, p_pred, ref_prob) -> float`: $1 - \frac{\text{BS}(y, p)}{\text{BS}(y, \text{ref\_prob})}$, where `ref_prob` is the empirical Up-rate computed strictly on Train (never Test).
* `expected_calibration_error(y_true, p_pred, n_bins=10) -> float`: Standard weighted-bin ECE.
* `diebold_mariano_test(y_true, p_model_a, p_model_b, loss="brier") -> dict`:
  * Computes loss differential $d_t = L(y_t, p_{a,t}) - L(y_t, p_{b,t})$ (negative $\bar{d}$ means Model A has lower error than Model B).
  * Uses Newey-West HAC variance estimator (default small lag, e.g., `max_lag=4` with Bartlett weights, falling back safely if variance is zero) and returns `mean_diff`, `dm_stat`, `p_value_two_sided`, and `n`.
* `evaluate_predictions(y_true, p_pred, ref_prob) -> dict`: Returns Brier Score, BSS, Log Loss, ROC-AUC, Accuracy @ 0.50, ECE, and mean predicted probability.

### B. Control Training & Benchmark Script (`src/models/train_financial_control.py`)
CLI entry point: `python -m src.models.train_financial_control`

1. **Candidate Models (All trained on Train, tuned/selected strictly on Validation Brier Score):**
   * **`base_rate` (Reference):** Constant predictor outputting `train_up_rate = train["outcome_up"].mean()`.
   * **`logistic_l2`:** `Pipeline([StandardScaler(), LogisticRegression(penalty="l2", solver="lbfgs", max_iter=1000, random_state=42)])`. Tune `C` across `[0.001, 0.01, 0.05, 0.1, 0.5, 1.0, 5.0]` on Validation Brier Score.
   * **`gbdt_raw`:** Shallow, regularized Gradient Boosted Trees (`LGBMClassifier` or fallback `HistGradientBoostingClassifier`), tuned over a small, disciplined grid (e.g., `max_depth` in `[2, 3]`, `learning_rate` in `[0.01, 0.03]`, `min_child_samples` / `min_samples_leaf` in `[50, 100]`, fixed `n_estimators` with early stopping on Validation log-loss/Brier or small `n_estimators` grid `[50, 100, 200]`) to prevent overfitting noisy 1h crypto returns.
   * **`gbdt_calibrated`:** Apply post-hoc Platt scaling (1D logistic regression on log-odds / predicted probabilities fit **strictly on Validation**) to the best `gbdt_raw` model. *(Note: To avoid selection bias on Validation when comparing calibrated vs. uncalibrated, use a clean out-of-fold / chronological sub-split inside Train or evaluate calibration honestly and document clearly; prefer fitting the Platt calibrator on a held-out chronological tail of Train, e.g., last 20% of Train, so Validation remains 100% untouched for fair model selection across all candidates!)*
2. **Model Selection & Final Test Evaluation:**
   * Select the single winning model (`winning_control_model`) with the **lowest Validation Brier Score** (note explicitly if `base_rate` itself wins or ties—do not force a worse model to win; report both the best learned model and `base_rate`).
   * Evaluate all candidate models **once** on the locked `binance` Test split (reporting full metrics + Diebold-Mariano test vs. `base_rate`).
   * Evaluate the best learned model + `base_rate` separately on the **330 `chainlink_twap60`** rows as a standalone regime-shift diagnostic.
3. **Artifacts Written Atomically:**
   * **`configs/benchmark_split.json`**: Exact split boundaries (`eventStartTime` start/end, row counts, `train_up_rate`, `random_seed`, feature count, and `winning_control_model`) so Phase 3/4 reuses the identical chronological windows.
   * **`data/processed/control_test_predictions.csv`**: One row per `binance` Test contract containing ID columns, `eventStartTime`, `settlement_oracle`, `outcome_up`, `p_base_rate`, `p_logistic_l2`, `p_gbdt_raw`, `p_gbdt_calibrated`, and `p_control` (the locked winning model's probability).
   * **`reports/control_benchmark_report.md`**: Clear, structured markdown report showing:
     * Split table (Train / Val / Test / Chainlink Diagnostic date ranges, counts, and class balance).
     * Validation and Test metrics tables (Brier Score, BSS, Log Loss, ROC-AUC, Accuracy, ECE, DM test vs. `base_rate`).
     * Top 10 features (standardized coefficients for Logistic Regression; gain/importance for GBDT).
     * Separate `chainlink_twap60` diagnostic table and brief interpretation.

### C. Unit Tests (`tests/unit/test_financial_control.py`)
* **`@pytest.mark.synthetic` (offline, no files in `data/`):**
  * Chronological split test: verifies exact 60/20/20 partition, strict monotonicity, zero overlap, and complete exclusion of `chainlink_twap60` from Train/Val/Test.
  * Banned-column guard test: verifies training raises `ValueError` if any column in `BANNED_FEATURE_COLS` is passed as a feature.
  * Metric correctness tests: verify `brier_score` (perfect=0.0, constant 0.5 on balanced=0.25), `brier_skill_score` (reference=0.0, perfect=1.0), `expected_calibration_error`, and `diebold_mariano_test` (detects clearly superior forecast with negative `dm_stat` and `p < 0.05`; returns ~0 on identical forecasts).
  * End-to-end synthetic pipeline determinism test (two runs produce identical predictions).
* **`@pytest.mark.data` (runs on generated outputs, skips cleanly if absent):**
  * Verifies `configs/benchmark_split.json`, `data/processed/control_test_predictions.csv`, and `reports/control_benchmark_report.md` exist and match expected row counts (Test rows == `8,408 - n_train - n_val`, all `settlement_oracle == "binance"`).
  * All predicted probabilities strictly within `[0, 1]`, zero NaNs/Infs, strictly ascending `eventStartTime`.

---

## 5. Verification Checklist (Must Pass Before Completion)
1. Run `python -m src.models.train_financial_control` — completes cleanly and generates `configs/benchmark_split.json`, `data/processed/control_test_predictions.csv`, and `reports/control_benchmark_report.md`.
2. Run `pytest` — all 73 existing tests PLUS all new `test_financial_control.py` tests pass.
3. Run `shasum -a 256 -c data/CHECKSUMS.sha256` — all 6 Phase 1A files remain `OK`.
4. Update `docs/ARCHITECTURE.md` and `README.md` briefly to reflect the new Phase 3A/4A control benchmark modules.
5. Do **not** commit automatically; paste the full Test & Regime-Shift metric tables from `reports/control_benchmark_report.md` in your summary for Architect review.
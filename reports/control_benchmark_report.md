# Financial Control Benchmark (Phase 3A/4A)

- GBDT backend: **histgradientboosting** (LightGBM unavailable at runtime, e.g. missing system `libomp`; fell back to `sklearn.ensemble.HistGradientBoostingClassifier`)
- Random seed: 42; features: 29 (`FINANCIAL_FEATURE_COLS`)
- Train Up-rate (reference probability for BSS): 0.50377
- Selected hyperparameters: logistic C=0.01; GBDT {'max_depth': 3, 'learning_rate': 0.03, 'min_samples_leaf': 100, 'n_estimators': 50}
- **Winning control model (lowest Validation Brier): `logistic_l2`**; best learned model: `logistic_l2`

## Splits

| split | rows | eventStartTime start | eventStartTime end | Up-rate |
|---|---:|---|---|---:|
| Train (binance) | 5,044 | 2025-12-01 18:00:00+00:00 | 2026-06-30 15:00:00+00:00 | 0.5038 |
| Validation (binance) | 1,681 | 2026-06-30 16:00:00+00:00 | 2026-09-08 17:00:00+00:00 | 0.5235 |
| Test (binance) | 1,683 | 2026-09-08 18:00:00+00:00 | 2026-11-17 23:00:00+00:00 | 0.4854 |
| Chainlink diagnostic (chainlink_twap60) | 330 | 2026-11-18 00:00:00+00:00 | 2026-12-01 17:00:00+00:00 | 0.4758 |

## Validation metrics (binance; used for model selection)

| model | Brier | BSS | LogLoss | ROC-AUC | Acc@0.5 | ECE | mean p |
|---|---:|---:|---:|---:|---:|---:|---:|
| base_rate | 0.24984 | 0.00000 | 0.6928 | n/a | 0.5235 | 0.0197 | 0.5038 |
| logistic_l2 | 0.24807 | 0.00708 | 0.6893 | 0.5490 | 0.5497 | 0.0197 | 0.5062 |
| gbdt_raw | 0.24893 | 0.00361 | 0.6910 | 0.5410 | 0.5289 | 0.0204 | 0.5034 |
| gbdt_calibrated | 0.24865 | 0.00476 | 0.6904 | 0.5387 | 0.5330 | 0.0136 | 0.5099 |

## Test metrics (binance; scored once)

DM: model A = candidate, model B = `base_rate`, Brier loss, Newey-West (Bartlett, lag 4); negative = candidate better.

| model | Brier | BSS | LogLoss | ROC-AUC | Acc@0.5 | ECE | mean p | DM stat vs base_rate | DM p (2-sided) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| base_rate | 0.25012 | 0.00000 | 0.6934 | n/a | 0.4854 | 0.0183 | 0.5038 | - | - |
| logistic_l2 | 0.25118 | -0.00424 | 0.6955 | 0.5166 | 0.5033 | 0.0327 | 0.5132 | 1.041 | 0.2977 |
| gbdt_raw | 0.25038 | -0.00102 | 0.6939 | 0.5172 | 0.5080 | 0.0211 | 0.5063 | 0.377 | 0.7062 |
| gbdt_calibrated | 0.25026 | -0.00055 | 0.6937 | 0.5177 | 0.5264 | 0.0190 | 0.5044 | 0.197 | 0.8441 |

## Top 10 features

### Logistic regression (standardized coefficients)

| feature | coef |
|---|---:|
| fin_up_frac_6h | -0.10698 |
| fin_vol_168h | -0.07848 |
| fin_parkinson_vol_24h | 0.06946 |
| fin_vol_ratio_1h_24h | -0.06438 |
| fin_prev_lower_wick_ratio | 0.06258 |
| fin_vol_zscore_24h | 0.05693 |
| fin_dist_sma_24h | 0.05504 |
| fin_vol_6h | -0.05469 |
| fin_vol_ratio_6h_168h | 0.05016 |
| fin_ret_72h | -0.04317 |

### GBDT (validation permutation importance (Brier increase))

| feature | importance |
|---|---:|
| fin_ret_1h | 0.001141 |
| fin_up_frac_6h | 0.000497 |
| fin_ret_6h | 0.000281 |
| fin_vol_168h | 0.000251 |
| fin_parkinson_vol_24h | 0.000199 |
| fin_ret_3h | 0.000071 |
| fin_prev_range_pct | 0.000069 |
| fin_prev_body_ratio | 0.000065 |
| fin_prev_lower_wick_ratio | 0.000059 |
| fin_dow_sin | 0.000047 |

## Regime-shift diagnostic: chainlink_twap60 (post-hoc, not pooled with binance)

`best_learned` = `logistic_l2` (trained on binance Train only). BSS reference = binance Train Up-rate. DM compares best learned vs `base_rate` on these rows.

| model | Brier | BSS | LogLoss | ROC-AUC | Acc@0.5 | ECE | mean p | DM stat vs base_rate | DM p (2-sided) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| best_learned | 0.25164 | -0.00577 | 0.6965 | 0.5025 | 0.5121 | 0.0274 | 0.4870 | 0.529 | 0.5970 |
| base_rate | 0.25020 | 0.00000 | 0.6935 | n/a | 0.4758 | 0.0280 | 0.5038 | - | - |

Interpretation: on the 330 chainlink rows the best learned model has Brier 0.25164 vs 0.25020 for `base_rate` (DM p=0.597). With so few rows and a different settlement oracle, treat this as a sanity check on regime shift, not as evidence of skill; the binance-regime Test table above is the locked control.

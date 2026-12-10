# Final Showdown: does smart-money psychology improve 1h SOL Up/Down forecasts? (TASK_12)

> ## Verdict: NULL / UNVERIFIED DIRECTIONAL RESULT
> No price + psychology track beat both the price-only control and the constant base rate on the held-out test set with one-sided Holm-adjusted p < 0.05 and a 95% block-bootstrap CI below zero.

- Held-out test: 1,683 binance-settled hours. Brier (lower is better): price-only control **0.25118**, constant base rate **0.25012**; B1 0.25026, B2 0.25202, B3 0.25028.
- Volatility (secondary): adding psychology **did not verifiably improve** next-hour volatility forecasts (test R² 0.0931 -> 0.0854, one-sided p 0.9881).

## Protocol

- Split locked in `configs/benchmark_split.json`: train / val / test are chronological and binance-settled; the chainlink rows are a separate diagnostic and are never pooled.
- Every candidate is fitted on **`train` only**, including the median imputer and scaler; the model is chosen by **`val` Brier**. Test predictions come from the train-fitted model (no refit on train + val), which is Track A's protocol.
- Candidates per track: L2 logistic, ElasticNet logistic, shallow gradient boosting (`histgradientboosting`), and its Platt-calibrated version. The constant base rate is a reference, not a Track B candidate, so every Track B model uses its features.
- Track A is the locked `p_control` column of `control_test_predictions.csv` and was not re-selected.
- **Which control:** the TASK_12 spec quotes 0.25012 as the Track A test Brier. In the locked run 0.25012 is the constant base rate and the price-only model scored 0.25118. An edge therefore has to beat both, a rule the Architect chose before any Track B model was scored on test.

## Primary results

### Test (held out, 1,683 hours)

| track | locked model | features | Brier | BSS | log loss | ROC-AUC | accuracy | ECE | std(p) |
|---|---|---|---|---|---|---|---|---|---|
| A: price only (locked control) | logistic_l2 (C=0.01) | 29 | 0.25118 | -0.00424 | 0.6955 | 0.5166 | 0.5033 | 0.0327 | 0.0419 |
| B1: price + LIWC + activity | elasticnet (C=0.01, l1_ratio=0.5) | 44 | 0.25026 | -0.00056 | 0.6937 | 0.5140 | 0.5062 | 0.0217 | 0.0241 |
| B2: price + CryptoBERT + activity | elasticnet (C=0.1, l1_ratio=0.5) | 41 | 0.25202 | -0.00757 | 0.6972 | 0.5080 | 0.4967 | 0.0414 | 0.0455 |
| B3: full hybrid | elasticnet (C=0.01, l1_ratio=0.5) | 52 | 0.25028 | -0.00063 | 0.6937 | 0.5137 | 0.5068 | 0.0217 | 0.0241 |
| constant base rate (reference) | train Up-rate | 0 | 0.25012 | +0.00000 | 0.6934 | n/a | 0.4854 | 0.0183 | 0.0000 |

### Validation (used for selection, so optimistic)

| track | locked model | features | Brier | BSS | log loss | ROC-AUC | accuracy | ECE | std(p) |
|---|---|---|---|---|---|---|---|---|---|
| A: price only (locked control) | logistic_l2 (C=0.01) | 29 | 0.24807 | +0.00708 | 0.6893 | 0.5490 | 0.5497 | 0.0197 | 0.0393 |
| B1: price + LIWC + activity | elasticnet (C=0.01, l1_ratio=0.5) | 44 | 0.24838 | +0.00585 | 0.6899 | 0.5529 | 0.5324 | 0.0223 | 0.0220 |
| B2: price + CryptoBERT + activity | elasticnet (C=0.1, l1_ratio=0.5) | 41 | 0.24784 | +0.00801 | 0.6888 | 0.5477 | 0.5384 | 0.0154 | 0.0438 |
| B3: full hybrid | elasticnet (C=0.01, l1_ratio=0.5) | 52 | 0.24838 | +0.00582 | 0.6899 | 0.5526 | 0.5283 | 0.0223 | 0.0220 |
| constant base rate (reference) | train Up-rate | 0 | 0.24984 | +0.00000 | 0.6928 | n/a | 0.5235 | 0.0197 | 0.0000 |

### Chainlink regime (exploratory, 330 hours)

| track | locked model | features | Brier | BSS | log loss | ROC-AUC | accuracy | ECE | std(p) |
|---|---|---|---|---|---|---|---|---|---|
| A: price only (locked control) | logistic_l2 (C=0.01) | 29 | 0.25164 | -0.00577 | 0.6965 | 0.5025 | 0.5121 | 0.0274 | 0.0475 |
| B1: price + LIWC + activity | elasticnet (C=0.01, l1_ratio=0.5) | 44 | 0.24947 | +0.00290 | 0.6921 | 0.5286 | 0.5212 | 0.0256 | 0.0234 |
| B2: price + CryptoBERT + activity | elasticnet (C=0.1, l1_ratio=0.5) | 41 | 0.25164 | -0.00577 | 0.6965 | 0.5031 | 0.5121 | 0.0307 | 0.0510 |
| B3: full hybrid | elasticnet (C=0.01, l1_ratio=0.5) | 52 | 0.24949 | +0.00283 | 0.6921 | 0.5281 | 0.5242 | 0.0257 | 0.0235 |
| constant base rate (reference) | train Up-rate | 0 | 0.25020 | +0.00000 | 0.6935 | n/a | 0.4758 | 0.0280 | 0.0000 |

![Test Brier by track](figures/ablation_brier_comparison.png)

## Statistical significance (test)

ΔBrier = track minus reference; negative favours the track. HLN-modified Diebold-Mariano (h = 1, Student t, 1682 df); moving-block bootstrap (2,000 resamples, 24h blocks, seed 42); Holm and Bonferroni across B1-B3. Clark-West is positive when the larger model helps; its nesting assumption is only approximate here (regularized, and the families can differ), and it is not part of the decision rule.

### Against Track A (price-only control)

| track | ΔBrier | 95% block-bootstrap CI | HLN-DM t | p (1-sided) | p (2-sided) | Holm p (1-sided) | Bonferroni p (1-sided) | Holm p (2-sided) | Clark-West | CW p (1-sided) | beats? |
|---|---|---|---|---|---|---|---|---|---|---|---|
| B1 | -0.00092 | [-0.00204, +0.00041] | -1.474 | 0.0703 | 0.1406 | 0.2109 | 0.2109 | 0.2812 | 2.511 | 0.0060 | no |
| B2 | +0.00083 | [-0.00002, +0.00166] | 2.048 | 0.9797 | 0.0407 | 0.9797 | 1.0000 | 0.1221 | -1.389 | 0.9176 | no |
| B3 | -0.00090 | [-0.00203, +0.00042] | -1.445 | 0.0743 | 0.1486 | 0.2109 | 0.2229 | 0.2812 | 2.482 | 0.0065 | no |

### Against the constant base rate

| track | ΔBrier | 95% block-bootstrap CI | HLN-DM t | p (1-sided) | p (2-sided) | Holm p (1-sided) | Bonferroni p (1-sided) | Holm p (2-sided) | Clark-West | CW p (1-sided) | beats? |
|---|---|---|---|---|---|---|---|---|---|---|---|
| B1 | +0.00014 | [-0.00107, +0.00125] | 0.235 | 0.5929 | 0.8143 | 1.0000 | 1.0000 | 1.0000 | 0.763 | 0.2227 | no |
| B2 | +0.00189 | [-0.00053, +0.00396] | 1.669 | 0.9524 | 0.0952 | 1.0000 | 1.0000 | 0.2857 | 0.232 | 0.4082 | no |
| B3 | +0.00016 | [-0.00106, +0.00127] | 0.265 | 0.6047 | 0.7907 | 1.0000 | 1.0000 | 1.0000 | 0.733 | 0.2317 | no |

![Cumulative Brier difference](figures/cumulative_brier_diff.png)

## What the best Track B uses: B2: price + CryptoBERT + activity

Best Track B by **val** Brier: `elasticnet (C=0.1, l1_ratio=0.5)`. Values are the standardized coefficient. They describe the fitted model and are not evidence that a feature predicts anything out of sample; collinear features share weight.

### Top 15 overall

| feature | namespace | value |
|---|---|---|
| `fin_up_frac_6h` | fin | -0.12038 |
| `act_tweet_count_1h` | act | -0.10522 |
| `fin_parkinson_vol_24h` | fin | +0.07732 |
| `fin_vol_168h` | fin | -0.07409 |
| `act_volume_zscore_1h_168h` | act | +0.07338 |
| `fin_vol_ratio_1h_24h` | fin | -0.06291 |
| `fin_prev_lower_wick_ratio` | fin | +0.06285 |
| `fin_dist_sma_24h` | fin | +0.06090 |
| `fin_vol_zscore_24h` | fin | +0.05846 |
| `fin_vol_6h` | fin | -0.05835 |
| `fin_hour_sin` | fin | -0.04988 |
| `fin_vol_ratio_6h_168h` | fin | +0.04742 |
| `fin_ret_72h` | fin | -0.04175 |
| `fin_rsi_14h` | fin | -0.04156 |
| `cb_orig_net_6h` | cb | -0.03896 |

### Top 3 per psychology namespace

| namespace | feature | value |
|---|---|---|
| cb | `cb_orig_net_6h` | -0.03896 |
| cb | `cb_anchor_minus_insider_6h` | +0.01559 |
| cb | `cb_net_author_eq_24h` | +0.00702 |
| act | `act_tweet_count_1h` | -0.10522 |
| act | `act_volume_zscore_1h_168h` | +0.07338 |
| act | `act_unique_authors_3h` | +0.00000 |

![Top feature effects](figures/top_feature_effects.png)

## Secondary: next-hour realized volatility

Target: `abs(log(close at T+1h / close at T))`. Ridge, alpha chosen on val MSE, fitted on train.

| model | features | ridge alpha | val R² | test R² | test RMSE | test MAE |
|---|---|---|---|---|---|---|
| Vol-A: price features | 29 | 1000 | 0.0913 | 0.0931 | 0.004403 | 0.002945 |
| Vol-B: price + psychology/activity | 52 | 1000 | 0.0845 | 0.0854 | 0.004422 | 0.002976 |

| comparison | ΔMSE (B - A) | 95% block-bootstrap CI | HLN-DM t | p (1-sided) | p (2-sided) |
|---|---|---|---|---|---|
| Vol-B vs Vol-A | +1.629e-07 | [+1.572e-09, +3.191e-07] | 2.262 | 0.9881 | 0.0238 |

Psychology/activity features **do not verifiably add** predictive power for volatility beyond price features (needs lower test MSE, one-sided p < 0.05 and a CI below zero).

## Calibration and Polymarket execution economics

Test probabilities of B2: price + CryptoBERT + activity.

![Reliability curves](figures/calibration_reliability.png)

### Deciles of predicted P(Up)

| decile | n | p range | mean p | observed Up rate | hit rate |
|---|---|---|---|---|---|
| 1 | 169 | 0.368-0.455 | 0.4320 | 0.4911 | 0.5089 |
| 2 | 169 | 0.455-0.474 | 0.4659 | 0.4556 | 0.5444 |
| 3 | 169 | 0.474-0.489 | 0.4816 | 0.5089 | 0.4911 |
| 4 | 168 | 0.489-0.501 | 0.4955 | 0.5000 | 0.5238 |
| 5 | 168 | 0.502-0.513 | 0.5077 | 0.4464 | 0.4464 |
| 6 | 168 | 0.513-0.525 | 0.5194 | 0.4881 | 0.4881 |
| 7 | 168 | 0.525-0.538 | 0.5312 | 0.4821 | 0.4821 |
| 8 | 168 | 0.538-0.554 | 0.5450 | 0.4464 | 0.4464 |
| 9 | 168 | 0.554-0.572 | 0.5616 | 0.5000 | 0.5000 |
| 10 | 168 | 0.572-0.668 | 0.5908 | 0.5357 | 0.5357 |

### Does confidence help?

| subset | hours | hit rate | approx. 95% half-width |
|---|---|---|---|
| all hours | 1,683 | 0.4967 | 0.0239 |
| abs(p - 0.5) > 0.05 | 513 | 0.5068 | 0.0433 |
| abs(p - 0.5) <= 0.05 | 1,170 | 0.4923 | 0.0286 |

### Break-even hit rate at a $0.50 price

Fee levels are the ones quoted in the task spec (not independently verified), treated as a fraction of the stake. A maker order pays no fee but may not fill, and fills are likelier when the price is moving against it.

| execution | half-spread paid | break-even hit rate | observed 49.67% minus break-even |
|---|---|---|---|
| maker limit order | 0.0¢ | 50.00% | -0.33 pts |
| maker limit order | 0.5¢ | 50.50% | -0.83 pts |
| maker limit order | 1.0¢ | 51.00% | -1.33 pts |
| taker, US (0.30%) | 0.0¢ | 50.15% | -0.48 pts |
| taker, US (0.30%) | 0.5¢ | 50.65% | -0.98 pts |
| taker, US (0.30%) | 1.0¢ | 51.15% | -1.48 pts |
| taker, Global peak (1.8%) | 0.0¢ | 50.90% | -1.23 pts |
| taker, Global peak (1.8%) | 0.5¢ | 51.41% | -1.74 pts |
| taker, Global peak (1.8%) | 1.0¢ | 51.92% | -2.24 pts |

The hit rate carries about ±2.4 points of sampling noise, which is larger than most of these cost differences. This is **not** a trading backtest: it assumes every hour could be bought at a $0.50 mid, uses no Polymarket price history and simulates no order-book fills.

## Disclosures

- **Selection look-ahead:** the 150-account cohort comes from a follow graph and follower counts captured in December 2026, after every split window. Any positive text result would be biased upward.
- **Corpus gap:** shard `batch_09_chunk_013` (15 accounts) is empty for about 4 days (2026-02-28 to 2026-03-03), inside `train`.
- **CryptoBERT bullish prior:** the model was trained on social-media trading text and scores only about 4% of this corpus as bearish; read `cb_*` as relative movements, not sentiment levels.
- **LIWC-22** is used under its non-commercial academic license.
- **No live CLOB order-book simulation**, slippage, or capital constraints.
- One test window (1,683 hours, about 10 weeks) in one market regime; a null result does not show that no effect exists, only that none was verified here.

## Appendix

### Diagnostic tracks (not part of the decision)

Test:

| track | locked model | features | Brier | BSS | log loss | ROC-AUC | accuracy | ECE | std(p) |
|---|---|---|---|---|---|---|---|---|---|
| B0: psychology only (appendix) | elasticnet (C=0.01, l1_ratio=0.5) | 23 | 0.25004 | +0.00033 | 0.6932 | 0.5048 | 0.4991 | 0.0178 | 0.0055 |
| price only, refit on the Track B grid | elasticnet (C=0.1, l1_ratio=0.5) | 29 | 0.25125 | -0.00450 | 0.6957 | 0.5156 | 0.5045 | 0.0317 | 0.0420 |

Validation:

| track | locked model | features | Brier | BSS | log loss | ROC-AUC | accuracy | ECE | std(p) |
|---|---|---|---|---|---|---|---|---|---|
| B0: psychology only (appendix) | elasticnet (C=0.01, l1_ratio=0.5) | 23 | 0.24980 | +0.00016 | 0.6927 | 0.5104 | 0.5128 | 0.0201 | 0.0054 |
| price only, refit on the Track B grid | elasticnet (C=0.1, l1_ratio=0.5) | 29 | 0.24800 | +0.00734 | 0.6891 | 0.5489 | 0.5425 | 0.0180 | 0.0401 |

Chainlink:

| track | locked model | features | Brier | BSS | log loss | ROC-AUC | accuracy | ECE | std(p) |
|---|---|---|---|---|---|---|---|---|---|
| B0: psychology only (appendix) | elasticnet (C=0.01, l1_ratio=0.5) | 23 | 0.24989 | +0.00122 | 0.6929 | 0.5323 | 0.5152 | 0.0279 | 0.0056 |
| price only, refit on the Track B grid | elasticnet (C=0.1, l1_ratio=0.5) | 29 | 0.25158 | -0.00552 | 0.6963 | 0.5020 | 0.4970 | 0.0424 | 0.0470 |

### Every validation candidate (val Brier; * = locked)

| candidate | B1 | B2 | B3 | B0 | price only |
|---|---|---|---|---|---|
| logistic_l2 C=0.001 | 0.24884 | 0.24806 | 0.24872 | 0.25032 | 0.24820 |
| logistic_l2 C=0.01 | 0.24932 | 0.24786 | 0.24918 | 0.25073 | 0.24807 |
| logistic_l2 C=0.05 | 0.24965 | 0.24807 | 0.24951 | 0.25081 | 0.24826 |
| logistic_l2 C=0.1 | 0.24974 | 0.24815 | 0.24960 | 0.25082 | 0.24832 |
| logistic_l2 C=0.5 | 0.24984 | 0.24822 | 0.24971 | 0.25084 | 0.24839 |
| logistic_l2 C=1.0 | 0.24985 | 0.24824 | 0.24973 | 0.25084 | 0.24840 |
| logistic_l2 C=5.0 | 0.24987 | 0.24826 | 0.24974 | 0.25084 | 0.24841 |
| elasticnet C=0.01, l1_ratio=0.2 | 0.24869 | 0.24808 | 0.24873 | 0.25048 | 0.24806 |
| elasticnet C=0.01, l1_ratio=0.5 | 0.24838 * | 0.24843 | 0.24838 * | 0.24980 * | 0.24842 |
| elasticnet C=0.1, l1_ratio=0.2 | 0.24950 | 0.24800 | 0.24938 | 0.25077 | 0.24817 |
| elasticnet C=0.1, l1_ratio=0.5 | 0.24923 | 0.24784 * | 0.24913 | 0.25075 | 0.24800 * |
| elasticnet C=0.5, l1_ratio=0.2 | 0.24978 | 0.24819 | 0.24965 | 0.25082 | 0.24835 |
| elasticnet C=0.5, l1_ratio=0.5 | 0.24969 | 0.24813 | 0.24956 | 0.25080 | 0.24829 |
| gbdt_raw max_depth=2, learning_rate=0.01, min_samples_leaf=50, n_estimators=50 | 0.24986 | 0.24983 | 0.24985 | 0.24997 | 0.24980 |
| gbdt_raw max_depth=2, learning_rate=0.01, min_samples_leaf=50, n_estimators=100 | 0.24985 | 0.24984 | 0.24989 | 0.25023 | 0.24979 |
| gbdt_raw max_depth=2, learning_rate=0.01, min_samples_leaf=50, n_estimators=200 | 0.25007 | 0.25004 | 0.25000 | 0.25059 | 0.25011 |
| gbdt_raw max_depth=2, learning_rate=0.01, min_samples_leaf=100, n_estimators=50 | 0.24976 | 0.24971 | 0.24976 | 0.24994 | 0.24968 |
| gbdt_raw max_depth=2, learning_rate=0.01, min_samples_leaf=100, n_estimators=100 | 0.24957 | 0.24940 | 0.24957 | 0.25017 | 0.24927 |
| gbdt_raw max_depth=2, learning_rate=0.01, min_samples_leaf=100, n_estimators=200 | 0.24950 | 0.24921 | 0.24943 | 0.25051 | 0.24913 |
| gbdt_raw max_depth=2, learning_rate=0.03, min_samples_leaf=50, n_estimators=50 | 0.24995 | 0.25005 | 0.24990 | 0.25048 | 0.24985 |
| gbdt_raw max_depth=2, learning_rate=0.03, min_samples_leaf=50, n_estimators=100 | 0.25043 | 0.25046 | 0.25030 | 0.25096 | 0.25075 |
| gbdt_raw max_depth=2, learning_rate=0.03, min_samples_leaf=50, n_estimators=200 | 0.25143 | 0.25160 | 0.25110 | 0.25229 | 0.25189 |
| gbdt_raw max_depth=2, learning_rate=0.03, min_samples_leaf=100, n_estimators=50 | 0.24951 | 0.24926 | 0.24942 | 0.25036 | 0.24902 |
| gbdt_raw max_depth=2, learning_rate=0.03, min_samples_leaf=100, n_estimators=100 | 0.24935 | 0.24914 | 0.24930 | 0.25073 | 0.24928 |
| gbdt_raw max_depth=2, learning_rate=0.03, min_samples_leaf=100, n_estimators=200 | 0.24947 | 0.24945 | 0.24942 | 0.25172 | 0.24970 |
| gbdt_raw max_depth=3, learning_rate=0.01, min_samples_leaf=50, n_estimators=50 | 0.24965 | 0.24968 | 0.24972 | 0.25022 | 0.24956 |
| gbdt_raw max_depth=3, learning_rate=0.01, min_samples_leaf=50, n_estimators=100 | 0.24958 | 0.24990 | 0.24962 | 0.25077 | 0.24967 |
| gbdt_raw max_depth=3, learning_rate=0.01, min_samples_leaf=50, n_estimators=200 | 0.24968 | 0.25039 | 0.24974 | 0.25164 | 0.25071 |
| gbdt_raw max_depth=3, learning_rate=0.01, min_samples_leaf=100, n_estimators=50 | 0.24947 | 0.24925 | 0.24945 | 0.25010 | 0.24916 |
| gbdt_raw max_depth=3, learning_rate=0.01, min_samples_leaf=100, n_estimators=100 | 0.24915 | 0.24897 | 0.24911 | 0.25063 | 0.24896 |
| gbdt_raw max_depth=3, learning_rate=0.01, min_samples_leaf=100, n_estimators=200 | 0.24868 | 0.24893 | 0.24863 | 0.25156 | 0.24908 |
| gbdt_raw max_depth=3, learning_rate=0.03, min_samples_leaf=50, n_estimators=50 | 0.24956 | 0.24986 | 0.24942 | 0.25140 | 0.25004 |
| gbdt_raw max_depth=3, learning_rate=0.03, min_samples_leaf=50, n_estimators=100 | 0.25027 | 0.25106 | 0.24997 | 0.25226 | 0.25164 |
| gbdt_raw max_depth=3, learning_rate=0.03, min_samples_leaf=50, n_estimators=200 | 0.25186 | 0.25332 | 0.25204 | 0.25371 | 0.25368 |
| gbdt_raw max_depth=3, learning_rate=0.03, min_samples_leaf=100, n_estimators=50 | 0.24898 | 0.24902 | 0.24904 | 0.25123 | 0.24893 |
| gbdt_raw max_depth=3, learning_rate=0.03, min_samples_leaf=100, n_estimators=100 | 0.24891 | 0.24894 | 0.24879 | 0.25215 | 0.24946 |
| gbdt_raw max_depth=3, learning_rate=0.03, min_samples_leaf=100, n_estimators=200 | 0.24982 | 0.25012 | 0.24952 | 0.25329 | 0.25054 |
| gbdt_calibrated | 0.24882 | 0.24857 | 0.24870 | 0.24982 | 0.24865 |

`gbdt_calibrated` reuses each track's best raw tree parameters.

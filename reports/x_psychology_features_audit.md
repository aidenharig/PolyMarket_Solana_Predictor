# X Psychology Features Audit (TASK_11, Phase 2B)

- Output: `data/processed/x_psychology_features.csv`, **8,738 market hours x 23 features** (keys `eventStartTime`, `regime`, `split`).
- Rows per split: train 5,044, val 1,681, test 1,683, chainlink 330.

## LIWC-22 psychometric audit

- Matched tweets: **167,614** (1:1 with the corpus). Scoring source: `liwc22_cli`.
- Wordless tweets omitted by LIWC-22 and restored as `WC=0`: 0. Tweets with `WC=0` in the cache: 0.
- Words per tweet: mean 21.16, median 12.

| window | median pooled words | 5th percentile | min | rows < 50 words | 5th pct clears 50-word floor |
|---|---|---|---|---|---|
| 6h | 2,078 | 618 | 83 | 0.00% | yes |
| 24h | 9,474 | 5,109 | 3,293 | 0.00% | yes |

## CryptoBERT audit

- Model: `ElKulako/cryptobert` at revision `9e37c910fe87727cb842a9ac55c6388256fe0f15`.
- Device: `mps`; inference time: 79.7 min; batch 128, max length 128.

| class (argmax) | share of tweets | mean probability |
|---|---|---|
| Bearish | 4.23% | 0.0457 |
| Neutral | 56.25% | 0.5219 |
| Bullish | 39.52% | 0.4323 |

| `cb_net` quantile | 0% | 1% | 5% | 25% | 50% | 75% | 95% | 99% | 100% |
|---|---|---|---|---|---|---|---|---|---|
| value | -0.995 | -0.836 | -0.047 | 0.284 | 0.429 | 0.556 | 0.704 | 0.786 | 0.965 |

## Feature completeness and distribution

### NaN % by split

| feature | train | val | test | chainlink |
|---|---|---|---|---|
| `liwc_tone_net_6h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `liwc_emo_anx_6h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `liwc_emo_anger_6h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `liwc_certitude_6h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `liwc_tentat_6h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `liwc_cogproc_6h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `liwc_risk_6h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `liwc_reward_6h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `liwc_focusfuture_6h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `liwc_tone_shock_6h_24h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `liwc_anx_shock_6h_24h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `cb_net_author_eq_1h` | 0.50% | 1.01% | 0.42% | 0.61% |
| `cb_net_author_eq_3h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `cb_net_author_eq_24h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `cb_net_shock_1h_24h` | 0.50% | 1.01% | 0.42% | 0.61% |
| `cb_net_shock_3h_24h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `cb_disagreement_3h` | 0.00% | 0.06% | 0.00% | 0.00% |
| `cb_orig_net_6h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `cb_anchor_minus_insider_6h` | 0.57% | 2.50% | 0.71% | 1.52% |
| `act_tweet_count_1h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `act_unique_authors_3h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `act_volume_zscore_1h_168h` | 0.00% | 0.00% | 0.00% | 0.00% |
| `act_reply_share_3h` | 0.00% | 0.00% | 0.00% | 0.00% |

### train (5,044 rows)

| feature | NaN % | mean | std | min | max |
|---|---|---|---|---|---|
| `liwc_tone_net_6h` | 0.00% | 1.5930 | 0.7320 | -1.3210 | 6.6462 |
| `liwc_emo_anx_6h` | 0.00% | 0.0543 | 0.0664 | 0.0000 | 0.6294 |
| `liwc_emo_anger_6h` | 0.00% | 0.0927 | 0.0898 | 0.0000 | 0.7967 |
| `liwc_certitude_6h` | 0.00% | 0.7904 | 0.2810 | 0.0000 | 2.2680 |
| `liwc_tentat_6h` | 0.00% | 2.1738 | 0.4794 | 0.3150 | 5.2081 |
| `liwc_cogproc_6h` | 0.00% | 11.2952 | 1.3256 | 6.6659 | 15.9668 |
| `liwc_risk_6h` | 0.00% | 0.3340 | 0.2103 | 0.0000 | 2.1012 |
| `liwc_reward_6h` | 0.00% | 0.3085 | 0.1817 | 0.0000 | 2.1834 |
| `liwc_focusfuture_6h` | 0.00% | 1.4717 | 0.4141 | 0.1089 | 3.9221 |
| `liwc_tone_shock_6h_24h` | 0.00% | 0.0169 | 0.6217 | -2.7216 | 4.1824 |
| `liwc_anx_shock_6h_24h` | 0.00% | 0.0006 | 0.0589 | -0.1756 | 0.4781 |
| `cb_net_author_eq_1h` | 0.50% | 0.3891 | 0.0977 | -0.8592 | 0.7263 |
| `cb_net_author_eq_3h` | 0.00% | 0.3917 | 0.0579 | 0.0356 | 0.5940 |
| `cb_net_author_eq_24h` | 0.00% | 0.3946 | 0.0255 | 0.3003 | 0.4651 |
| `cb_net_shock_1h_24h` | 0.50% | -0.0056 | 0.0969 | -1.2472 | 0.3176 |
| `cb_net_shock_3h_24h` | 0.00% | -0.0029 | 0.0557 | -0.3311 | 0.2092 |
| `cb_disagreement_3h` | 0.00% | 0.2116 | 0.0785 | 0.0275 | 0.6543 |
| `cb_orig_net_6h` | 0.00% | 0.3724 | 0.0710 | 0.0057 | 0.6317 |
| `cb_anchor_minus_insider_6h` | 0.57% | -0.0060 | 0.0999 | -1.0402 | 0.4790 |
| `act_tweet_count_1h` | 0.00% | 2.7730 | 0.7641 | 0.0000 | 4.5850 |
| `act_unique_authors_3h` | 0.00% | 21.8184 | 10.6426 | 2.0000 | 64.0000 |
| `act_volume_zscore_1h_168h` | 0.00% | -0.0047 | 1.0147 | -1.7764 | 5.3743 |
| `act_reply_share_3h` | 0.00% | 0.6779 | 0.0994 | 0.2353 | 1.0000 |

### val (1,681 rows)

| feature | NaN % | mean | std | min | max |
|---|---|---|---|---|---|
| `liwc_tone_net_6h` | 0.00% | 1.7455 | 0.7191 | -1.9376 | 5.4152 |
| `liwc_emo_anx_6h` | 0.00% | 0.0801 | 0.0848 | 0.0000 | 0.6272 |
| `liwc_emo_anger_6h` | 0.00% | 0.0985 | 0.1043 | 0.0000 | 0.9180 |
| `liwc_certitude_6h` | 0.00% | 0.7587 | 0.2884 | 0.0000 | 3.1574 |
| `liwc_tentat_6h` | 0.00% | 2.1197 | 0.5096 | 0.6909 | 4.5128 |
| `liwc_cogproc_6h` | 0.00% | 10.9803 | 1.4215 | 6.6828 | 16.5353 |
| `liwc_risk_6h` | 0.00% | 0.3310 | 0.2118 | 0.0000 | 2.0520 |
| `liwc_reward_6h` | 0.00% | 0.3166 | 0.1851 | 0.0000 | 1.7029 |
| `liwc_focusfuture_6h` | 0.00% | 1.3999 | 0.4489 | 0.0000 | 4.6519 |
| `liwc_tone_shock_6h_24h` | 0.00% | 0.0668 | 0.6371 | -2.7662 | 3.8316 |
| `liwc_anx_shock_6h_24h` | 0.00% | -0.0026 | 0.0750 | -0.1663 | 0.5526 |
| `cb_net_author_eq_1h` | 1.01% | 0.3909 | 0.1122 | -0.9199 | 0.7186 |
| `cb_net_author_eq_3h` | 0.00% | 0.3930 | 0.0615 | -0.1515 | 0.5753 |
| `cb_net_author_eq_24h` | 0.00% | 0.3949 | 0.0222 | 0.3251 | 0.4551 |
| `cb_net_shock_1h_24h` | 1.01% | -0.0041 | 0.1113 | -1.3138 | 0.3177 |
| `cb_net_shock_3h_24h` | 0.00% | -0.0018 | 0.0593 | -0.5237 | 0.1854 |
| `cb_disagreement_3h` | 0.06% | 0.2177 | 0.0828 | 0.0235 | 0.6429 |
| `cb_orig_net_6h` | 0.00% | 0.3720 | 0.0721 | 0.0018 | 0.5952 |
| `cb_anchor_minus_insider_6h` | 2.50% | 0.0091 | 0.1058 | -1.0060 | 0.3999 |
| `act_tweet_count_1h` | 0.00% | 2.6506 | 0.8005 | 0.0000 | 4.5539 |
| `act_unique_authors_3h` | 0.00% | 21.2385 | 10.9217 | 1.0000 | 59.0000 |
| `act_volume_zscore_1h_168h` | 0.00% | 0.0264 | 1.0109 | -1.5595 | 4.6163 |
| `act_reply_share_3h` | 0.00% | 0.6727 | 0.1010 | 0.2500 | 1.0000 |

### test (1,683 rows)

| feature | NaN % | mean | std | min | max |
|---|---|---|---|---|---|
| `liwc_tone_net_6h` | 0.00% | 1.7418 | 0.7291 | -0.2916 | 6.4565 |
| `liwc_emo_anx_6h` | 0.00% | 0.0911 | 0.0986 | 0.0000 | 0.9704 |
| `liwc_emo_anger_6h` | 0.00% | 0.0792 | 0.0791 | 0.0000 | 0.5709 |
| `liwc_certitude_6h` | 0.00% | 0.7024 | 0.2376 | 0.0000 | 1.5201 |
| `liwc_tentat_6h` | 0.00% | 2.1115 | 0.5029 | 0.4901 | 4.2123 |
| `liwc_cogproc_6h` | 0.00% | 10.5742 | 1.4098 | 5.8828 | 15.6446 |
| `liwc_risk_6h` | 0.00% | 0.3617 | 0.2100 | 0.0000 | 1.5572 |
| `liwc_reward_6h` | 0.00% | 0.3159 | 0.1972 | 0.0000 | 1.5113 |
| `liwc_focusfuture_6h` | 0.00% | 1.3797 | 0.4112 | 0.0000 | 3.9871 |
| `liwc_tone_shock_6h_24h` | 0.00% | 0.0801 | 0.6542 | -1.9124 | 4.8168 |
| `liwc_anx_shock_6h_24h` | 0.00% | 0.0000 | 0.0890 | -0.2376 | 0.8470 |
| `cb_net_author_eq_1h` | 0.42% | 0.3958 | 0.0990 | -0.7290 | 0.8124 |
| `cb_net_author_eq_3h` | 0.00% | 0.3972 | 0.0592 | 0.0419 | 0.6673 |
| `cb_net_author_eq_24h` | 0.00% | 0.4012 | 0.0215 | 0.3416 | 0.4700 |
| `cb_net_shock_1h_24h` | 0.42% | -0.0054 | 0.0979 | -1.1151 | 0.4125 |
| `cb_net_shock_3h_24h` | 0.00% | -0.0040 | 0.0572 | -0.3901 | 0.2394 |
| `cb_disagreement_3h` | 0.00% | 0.2177 | 0.0778 | 0.0201 | 0.5526 |
| `cb_orig_net_6h` | 0.00% | 0.3724 | 0.0644 | 0.0410 | 0.5647 |
| `cb_anchor_minus_insider_6h` | 0.71% | -0.0074 | 0.1143 | -1.0796 | 0.4156 |
| `act_tweet_count_1h` | 0.00% | 2.7771 | 0.7288 | 0.0000 | 4.5433 |
| `act_unique_authors_3h` | 0.00% | 23.0927 | 10.5664 | 2.0000 | 59.0000 |
| `act_volume_zscore_1h_168h` | 0.00% | 0.0024 | 1.0058 | -1.6077 | 5.3504 |
| `act_reply_share_3h` | 0.00% | 0.6349 | 0.0991 | 0.2174 | 1.0000 |

### chainlink (330 rows)

| feature | NaN % | mean | std | min | max |
|---|---|---|---|---|---|
| `liwc_tone_net_6h` | 0.00% | 1.7758 | 0.7379 | -0.2771 | 4.3186 |
| `liwc_emo_anx_6h` | 0.00% | 0.0963 | 0.0903 | 0.0000 | 0.4895 |
| `liwc_emo_anger_6h` | 0.00% | 0.0806 | 0.0853 | 0.0000 | 0.4993 |
| `liwc_certitude_6h` | 0.00% | 0.7209 | 0.1885 | 0.2271 | 1.2706 |
| `liwc_tentat_6h` | 0.00% | 2.1296 | 0.4944 | 1.0556 | 3.3792 |
| `liwc_cogproc_6h` | 0.00% | 10.5784 | 1.4671 | 6.7668 | 14.2851 |
| `liwc_risk_6h` | 0.00% | 0.3471 | 0.1963 | 0.0000 | 1.0147 |
| `liwc_reward_6h` | 0.00% | 0.2298 | 0.1493 | 0.0000 | 0.6424 |
| `liwc_focusfuture_6h` | 0.00% | 1.3507 | 0.3700 | 0.1650 | 2.2451 |
| `liwc_tone_shock_6h_24h` | 0.00% | 0.0362 | 0.6692 | -2.2359 | 1.9987 |
| `liwc_anx_shock_6h_24h` | 0.00% | -0.0021 | 0.0830 | -0.2397 | 0.3869 |
| `cb_net_author_eq_1h` | 0.61% | 0.3855 | 0.1033 | -0.1886 | 0.7321 |
| `cb_net_author_eq_3h` | 0.00% | 0.3862 | 0.0591 | 0.0929 | 0.5724 |
| `cb_net_author_eq_24h` | 0.00% | 0.3935 | 0.0177 | 0.3423 | 0.4362 |
| `cb_net_shock_1h_24h` | 0.61% | -0.0079 | 0.1023 | -0.5814 | 0.3132 |
| `cb_net_shock_3h_24h` | 0.00% | -0.0072 | 0.0577 | -0.2741 | 0.1536 |
| `cb_disagreement_3h` | 0.00% | 0.2177 | 0.0772 | 0.0616 | 0.5718 |
| `cb_orig_net_6h` | 0.00% | 0.3656 | 0.0659 | 0.1175 | 0.5071 |
| `cb_anchor_minus_insider_6h` | 1.52% | -0.0285 | 0.1389 | -1.0088 | 0.3217 |
| `act_tweet_count_1h` | 0.00% | 2.6731 | 0.7504 | 0.0000 | 4.2341 |
| `act_unique_authors_3h` | 0.00% | 21.1182 | 10.0676 | 4.0000 | 45.0000 |
| `act_volume_zscore_1h_168h` | 0.00% | -0.1040 | 0.9819 | -1.4826 | 3.9741 |
| `act_reply_share_3h` | 0.00% | 0.6292 | 0.0948 | 0.3077 | 0.8519 |

## Train-only sanity diagnostics

Strictly the `train` split (5,044 rows); no val, test or chainlink target is read. Realized 1h volatility is the absolute log return of the target hour (5,033 rows with the next hour also in train). These are univariate descriptions, not significance tests, and must not be used to drop or add pre-registered features.

| feature | n | Pearson `outcome_up` | Spearman `outcome_up` | Pearson vol | Spearman vol |
|---|---|---|---|---|---|
| `liwc_tone_net_6h` | 5,044 | -0.0171 | -0.0105 | -0.0287 | -0.0314 |
| `liwc_emo_anx_6h` | 5,044 | -0.0163 | -0.0149 | 0.0518 | 0.0584 |
| `liwc_emo_anger_6h` | 5,044 | -0.0108 | -0.0067 | 0.0140 | 0.0191 |
| `liwc_certitude_6h` | 5,044 | -0.0145 | -0.0099 | -0.0080 | -0.0068 |
| `liwc_tentat_6h` | 5,044 | 0.0040 | 0.0092 | -0.0183 | -0.0365 |
| `liwc_cogproc_6h` | 5,044 | -0.0073 | -0.0059 | -0.0410 | -0.0515 |
| `liwc_risk_6h` | 5,044 | -0.0072 | 0.0025 | 0.0209 | 0.0235 |
| `liwc_reward_6h` | 5,044 | -0.0065 | -0.0077 | 0.0005 | -0.0043 |
| `liwc_focusfuture_6h` | 5,044 | 0.0185 | 0.0159 | 0.0107 | 0.0086 |
| `liwc_tone_shock_6h_24h` | 5,044 | -0.0307 | -0.0317 | -0.0131 | -0.0201 |
| `liwc_anx_shock_6h_24h` | 5,044 | -0.0132 | -0.0153 | 0.0333 | 0.0326 |
| `cb_net_author_eq_1h` | 5,019 | -0.0115 | -0.0085 | 0.0116 | -0.0016 |
| `cb_net_author_eq_3h` | 5,044 | -0.0139 | -0.0089 | -0.0079 | -0.0179 |
| `cb_net_author_eq_24h` | 5,044 | -0.0058 | -0.0048 | 0.0003 | 0.0055 |
| `cb_net_shock_1h_24h` | 5,019 | -0.0100 | -0.0090 | 0.0119 | -0.0016 |
| `cb_net_shock_3h_24h` | 5,044 | -0.0117 | -0.0072 | -0.0084 | -0.0180 |
| `cb_disagreement_3h` | 5,044 | 0.0087 | 0.0088 | 0.0132 | 0.0191 |
| `cb_orig_net_6h` | 5,044 | -0.0215 | -0.0188 | -0.0203 | -0.0208 |
| `cb_anchor_minus_insider_6h` | 5,015 | 0.0100 | 0.0065 | 0.0087 | 0.0043 |
| `act_tweet_count_1h` | 5,044 | -0.0128 | -0.0036 | 0.1076 | 0.1062 |
| `act_unique_authors_3h` | 5,044 | -0.0041 | -0.0026 | 0.1089 | 0.0905 |
| `act_volume_zscore_1h_168h` | 5,044 | 0.0053 | -0.0040 | 0.1072 | 0.0922 |
| `act_reply_share_3h` | 5,044 | -0.0001 | -0.0096 | -0.0759 | -0.0789 |

### Top 10 inter-feature correlations (train, Pearson)

| feature A | feature B | r |
|---|---|---|
| `cb_net_author_eq_1h` | `cb_net_shock_1h_24h` | 0.966 |
| `cb_net_author_eq_3h` | `cb_net_shock_3h_24h` | 0.900 |
| `liwc_emo_anx_6h` | `liwc_anx_shock_6h_24h` | 0.879 |
| `act_tweet_count_1h` | `act_volume_zscore_1h_168h` | 0.873 |
| `liwc_tone_net_6h` | `liwc_tone_shock_6h_24h` | 0.800 |
| `act_tweet_count_1h` | `act_unique_authors_3h` | 0.784 |
| `act_unique_authors_3h` | `act_volume_zscore_1h_168h` | 0.734 |
| `cb_net_author_eq_3h` | `cb_disagreement_3h` | -0.631 |
| `liwc_tentat_6h` | `liwc_cogproc_6h` | 0.630 |
| `cb_net_shock_3h_24h` | `cb_disagreement_3h` | -0.582 |

### Strongest LIWC-22 vs. CryptoBERT correlations (train, Pearson)

| LIWC feature | CryptoBERT feature | r |
|---|---|---|
| `liwc_cogproc_6h` | `cb_net_author_eq_24h` | -0.172 |
| `liwc_tone_net_6h` | `cb_orig_net_6h` | 0.172 |
| `liwc_cogproc_6h` | `cb_orig_net_6h` | -0.143 |
| `liwc_tone_net_6h` | `cb_net_author_eq_24h` | 0.141 |
| `liwc_tentat_6h` | `cb_net_author_eq_24h` | -0.122 |

## Anti-leakage checklist

- [x] Engagement columns (`like_count`, `reply_count`, `retweet_count`, `view_count`) are never read.
- [x] Strict cutoff `T - W <= created_at < eventStartTime`, asserted on every window of every row.
- [x] No full-dataset normalization; the volume z-score uses only hourly bins in `[T - 168h, T)`.
- [x] No backfill or imputation: empty windows stay `NaN`.
- [x] Target diagnostics use the `train` split only.

## Methodological disclosures

- **Selection look-ahead:** the 150-account cohort comes from a follow graph and follower counts captured after every split window.
- **Survivorship in text:** deleted or suspended tweets are absent; edited tweets show their latest text.
- **Known corpus gap:** shard `batch_09_chunk_013` (15 accounts) has no tweet from 2026-02-28T18:00Z to 2026-03-03T17:52Z, inside `train`; accepted without a re-pull (see `reports/x_corpus_audit.md`).
- **LIWC-22 license:** used under its non-commercial academic license; any commercial use of the `liwc_*` features needs a separate license.
- The two oracle regimes are kept apart by the `regime` and `split` columns; never pool them without the flag.

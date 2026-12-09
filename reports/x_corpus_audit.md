# X Smart-Money Corpus Audit (TASK_10, Phase 1D step 2)

- Window (from `configs/benchmark_split.json`): 2025-11-29T18:00:00Z -> 2026-12-01T17:00:00Z.
- Corpus: `data/processed/x_smart_money_tweets.csv`, **167,614 tweets** from 149 accounts.

## Pull status

- Shards complete: **530/530**; empty shards: 0.
- Fetched between 2026-12-04T03:05:49Z and 2026-12-09T04:43:17Z.
- Estimated cumulative spend: **2,585,100 credits = $25.85** (2,558,130 in the completed shards). Estimates from the published schedule, not the account balance.
- Page-capped shards: none.
- Repeated-cursor shards (the run was ended and restarted): none.
- Watermark-restart recovery: 1,201 restarts; **24,224 tweets** (14.5% of 167,614 stored) were returned only after a restart, in 116 shards.
- Restart-capped shards: none.
- Suspected truncation (no tweet in the first 24h of a multi-account shard): batch_09_chunk_013.

| cleaning step | tweets |
|---|---|
| raw | 167,614 |
| missing_id_or_time | 0 |
| retweet | 0 |
| outside_window | 0 |
| author_not_in_cohort | 0 |
| empty_text | 0 |
| duplicate_id | 0 |
| kept | 167,614 |

## Cohort

- 150 accounts: 15 seed anchors + 135 discovered insiders (`data/interim/x_smart_money_cohort_150.csv`). `0xMert_` is replaced by `mert`.
- Anti-survivorship filter (`created_at` missing or after `train` start): 246 of 28,232 eligible candidates excluded; 0 of them ranked high enough to have made the cohort.
- Anchors lacking `created_at` (kept): none.
- Handle batches: 10; longest query 357 of 512 characters.
- Accounts with no tweet in the corpus: 1 (hellochow).

## Per-split coverage

Hour bins are [h, h+1h). A 12h window is [h - 12h, h) for decision hour h, so it ends strictly before the decision; warm-up hours without a full lookback are skipped.

| split | from | to | hours | tweets | tweets/hour | hours with >= 1 | 12h windows >= 10 | max empty-hour gap |
|---|---|---|---|---|---|---|---|---|
| warmup | 2025-11-29T18:00:00Z | 2025-12-01T18:00:00Z | 48 | 999 | 20.81 | 100.0% | 100.0% | 0 |
| train | 2025-12-01T18:00:00Z | 2026-06-30T16:00:00Z | 5,062 | 99,018 | 19.56 | 99.5% | 100.0% | 1 |
| val | 2026-06-30T16:00:00Z | 2026-09-08T18:00:00Z | 1,682 | 29,633 | 17.62 | 99.0% | 100.0% | 2 |
| test | 2026-09-08T18:00:00Z | 2026-11-18T00:00:00Z | 1,686 | 32,200 | 19.10 | 99.6% | 100.0% | 1 |
| chainlink | 2026-11-18T00:00:00Z | 2026-12-01T17:00:00Z | 329 | 5,764 | 17.52 | 99.4% | 100.0% | 1 |

## Replies vs. original posts

Replies are 66.6% of the corpus (`is_reply`); quotes 16.9%.

| split | reply share | all tweets/hour | original-only tweets/hour |
|---|---|---|---|
| warmup | 76.6% | 20.81 | 4.88 |
| train | 67.6% | 19.56 | 6.33 |
| val | 67.2% | 17.62 | 5.78 |
| test | 63.2% | 19.10 | 7.02 |
| chainlink | 63.3% | 17.52 | 6.43 |

## Author concentration (top 15)

| # | account | seed anchor | tweets | share | over 10%? |
|---|---|---|---|---|---|
| 1 | `toly` | Y | 10,098 | 6.0% | no |
| 2 | `laurashin` | N | 8,542 | 5.1% | no |
| 3 | `mert` | Y | 8,092 | 4.8% | no |
| 4 | `therealchaseeb` | N | 8,064 | 4.8% | no |
| 5 | `cavemanloverboy` | N | 6,180 | 3.7% | no |
| 6 | `austin_federa` | Y | 4,606 | 2.7% | no |
| 7 | `nickyscanz` | N | 4,227 | 2.5% | no |
| 8 | `trentdotsol` | N | 4,134 | 2.5% | no |
| 9 | `vibhu` | Y | 3,990 | 2.4% | no |
| 10 | `solanaevents` | N | 3,760 | 2.2% | no |
| 11 | `alessandrod` | N | 3,376 | 2.0% | no |
| 12 | `colludingnode` | N | 3,284 | 2.0% | no |
| 13 | `kdotbulk` | N | 3,180 | 1.9% | no |
| 14 | `pokerchessman` | N | 3,120 | 1.9% | no |
| 15 | `eden_` | N | 2,979 | 1.8% | no |

## Caveats for TASK_11

- **Selection look-ahead:** the cohort comes from a follow graph and follower counts captured after every split window. The `created_at` filter removes accounts that did not exist yet, not this bias.
- **Post-decision columns:** `like_count`, `reply_count`, `retweet_count`, `view_count` are totals as of pull time. Never use them as features or weights.
- **Survivorship in text:** deleted or suspended tweets are absent; edited tweets show their latest text.
- Only `lang:en` non-retweets were requested.
- Text features must be aggregated over lookbacks ending strictly before `eventStartTime`.

## TASK_11 readiness

**CONDITIONAL.**

- [x] all shards complete: 530/530
- [ ] no page-capped, restart-capped or suspected-truncated shards: 0 / 0 / 1
- [x] train/val/test 12h windows with >= 10 tweets: worst split 100.0% (need >= 95%)
- [x] largest single-account share 6.0% (limit 10%)

GO if every check passes; NO-GO if shards are missing or any core split is below 50% rolling coverage; otherwise CONDITIONAL. The Architect makes the final call.

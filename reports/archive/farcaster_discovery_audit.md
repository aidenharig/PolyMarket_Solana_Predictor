# Farcaster Discovery Audit (Phase 1B, step 1)

- Raw pull: `data/raw/farcaster_discovery_raw.json`, fetched_at 2026-12-02T00:19:28Z; 152 API calls (cap 240).
- Target window: 2025-12-01 18:00Z -> 2026-12-01 18:00Z.
- `priority_mode` on cast search: **used** (when active it restricts Step B hits to power-badge authors, so Step B is biased to high-signal users by construction; channel quality shares come only from the unfiltered channel-feed samples).
- Channels found in search: 143; sampled candidates: 22; high-signal Solana-active users: 292.
- Non-fatal API errors: 0

## Ranking method

score = relevance * (0.50 * `quality_cast_share` + 0.30 * activity + 0.20 * created-on/before-2025-12-01), where relevance = min(1, `sol_keyword_share` / 0.25) gates the whole score (a room with no Solana content scores ~0 however high-quality), and activity = 0.5 * min(1, unique_authors/30) + 0.5 * min(1, est_quality_casts_per_day/5). Channels failing the floor (>= 10 unique authors and >= 1.0 quality casts/day) have the score halved. Quality author = power badge or Neynar score >= 0.70 (diagnostic at >= 0.55 in the CSV). Ranking never uses outcomes or SOL returns. `flag_spam_risk` = quality share < 10% and >= 50 casts/day; `flag_broad_mainstream` = keyword share < 5% and >= 50 casts/day; `flag_single_author_dominated` = one author wrote >= 50% of the sample.

Author-schema note: `power_badge` is present on 0 of 6,226 sampled author objects (0 True); where the field is absent, quality rests on the Neynar score alone.

## Top 15 hubs

| rank | channel | score | sol share | quality share | q casts/day | authors | floor | pre-start | flags |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `solana` | 0.710 | 0.280 | 0.623 | 1.63 | 59 | Y | Y | 1-author |
| 2 | `crypto` | 0.546 | 0.243 | 0.170 | 4.87 | 26 | Y | Y | - |
| 3 | `solana-security` | 0.342 | 0.703 | 0.838 | 0.03 | 13 | N | Y | 1-author |
| 4 | `solana-art` | 0.334 | 0.234 | 0.936 | 0.04 | 9 | N | Y | - |
| 5 | `solana-nfts` | 0.313 | 0.270 | 0.545 | 0.11 | 120 | N | Y | - |
| 6 | `sol` | 0.308 | 0.563 | 0.517 | 0.24 | 157 | N | Y | - |
| 7 | `solana-dev` | 0.224 | 0.282 | 0.197 | 0.01 | 51 | N | Y | - |
| 8 | `solana-shitcoin` | 0.210 | 0.232 | 0.205 | 0.02 | 72 | N | Y | - |
| 9 | `decrypt` | 0.114 | 0.067 | 1.000 | 11.47 | 1 | N | Y | 1-author |
| 10 | `harecrypta` | 0.095 | 0.030 | 0.830 | 1.31 | 28 | Y | Y | 1-author |
| 11 | `replyors` | 0.040 | 0.013 | 0.633 | 2.58 | 72 | Y | Y | - |
| 12 | `cryptoart` | 0.039 | 0.013 | 0.613 | 2.65 | 62 | Y | Y | - |
| 13 | `replyguys` | 0.033 | 0.010 | 0.670 | 23.43 | 46 | Y | Y | - |
| 14 | `solana-defi` | 0.029 | 0.040 | 0.013 | 0.01 | 264 | N | Y | - |
| 15 | `founders` | 0.022 | 0.010 | 0.310 | 1.41 | 86 | Y | Y | - |

## Top 15 seed smart-money users

| fid | username | power badge | score | followers | sol casts | top channels |
|---|---|---|---|---|---|---|
| 280069 | hasnainshah | N | 0.84 | 1546 | 171 | decrypt;crypto;solana |
| 1078705 | xthread | N | 0.71 | 9766 | 48 | - |
| 239748 | vlady | N | 0.99 | 20762 | 33 | vlady;replyguys;founders |
| 236471 | 110bnb | N | 0.85 | 1139 | 27 | - |
| 527771 | eljuniordiaz.eth | N | 0.98 | 9252 | 27 | sol;solana;appreciation |
| 452923 | dr1ve | N | 0.78 | 414 | 26 | - |
| 290390 | decrypt | N | 0.83 | 977 | 23 | decrypt |
| 19677 | 0xgib | N | 0.96 | 1547 | 18 | solana-security |
| 519381 | 0xkopl | N | 0.96 | 7624 | 15 | - |
| 276756 | tronghatachi.base.eth | N | 0.82 | 4032 | 11 | - |
| 451344 | renatov.eth | N | 0.97 | 8401 | 10 | harecrypta |
| 288936 | vap | N | 0.72 | 1121 | 9 | sol |
| 315420 | t0xblock | N | 0.92 | 1117 | 8 | - |
| 1371361 | frustration | N | 0.88 | 8092 | 8 | - |
| 376849 | zuzilong | N | 0.79 | 592 | 7 | tdgem |

Diagnostic: Solana-active users at the strict criterion = 292; at the fallback score >= 0.55 (or power badge) = 311.

## 1-year historical depth probe

Probes run at fetch time on the top 5 hubs of the ranking then in force (extra pages capped at 15, stop as soon as a cast at or before 2025-12-01 18:00Z is seen). **1 of the current top 5 hubs have probes.**

| rank | channel | created_at | probe oldest ts | extra pages | stop reason | reaches 2025-12-01 |
|---|---|---|---|---|---|---|
| 1 | `solana` | 2023-08-02T22:33:26.809000+00:00 | 2025-12-11T13:46:07+00:00 | 15 | page_cap | False |
| 10 | `harecrypta` | 2024-02-06T09:45:48.936000+00:00 | 2025-12-01T07:49:09+00:00 | 4 | reached_train_start | True |
| 13 | `replyguys` | 2024-02-02T22:51:17.047000+00:00 | 2026-10-17T02:55:10+00:00 | 15 | page_cap | False |
| 16 | `ethereum` | 2023-08-02T22:33:26.809000+00:00 | 2026-03-22T00:30:27+00:00 | 15 | page_cap | False |
| 19 | `base` | 2023-08-17T19:23:11.150000+00:00 | 2026-04-20T14:58:18+00:00 | 15 | page_cap | False |

## TASK_08 budget estimate

Hubs passing the activity floor among the top 15: 7. Estimated pages (100 casts/page) to cover 365 days for them: **323** (per hub: `solana` 19, `crypto` 105, `harecrypta` 7, `replyors` 15, `cryptoart` 16, `replyguys` 144, `founders` 17). Each page is one API call; per-call credit cost depends on the Neynar plan and must be confirmed before TASK_08.

## Go / no-go: Farcaster historical coverage

**CONDITIONAL.** 1/5 probed hubs reach 2025-12-01 within the sample/probe; 4 stopped at the 15-extra-page cap (inconclusive); 0 were created after the window start. Only 1 of the current top 5 hubs were probed.

Rule: GO if >= 2 probed hubs reach the window start; NO-GO if none do and none are merely page-capped; otherwise CONDITIONAL (inconclusive probes need a deeper follow-up in TASK_08). The Architect makes the final call.

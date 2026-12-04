# X Smart-Money Discovery Audit (TASK_09, Phase 1D step 1)

- Raw pull: `data/raw/x_discovery_raw.json`, fetched_at 2026-12-04T02:11:01Z.
- All dates derive from `configs/benchmark_split.json`; probe slices lie inside `train` (2025-12-01T18:00:00Z -> 2026-06-30T15:00:00Z).

## Credit and request summary

- Estimated spend: **71,463 credits = $0.71** of a 500,000-credit ($5.00) budget; 352 requests.
- Stop reason: none (completed).
- Credits are estimated from the published schedule, not read from the account balance.

| endpoint | calls | items returned | credits |
|---|---|---|---|
| `/twitter/tweet/advanced_search` | 57 | 976 | 14,730 |
| `/twitter/user/followings` | 280 | 54,501 | 56,463 |
| `/twitter/user/info` | 15 | 15 | 270 |

## Anchors and follow-graph traversal

| anchor | pillar | verified | reported following | fetched | coverage | pages | cursor exhausted | full | note |
|---|---|---|---|---|---|---|---|---|---|
| `toly` | core_protocol | Y | 7,438 | 7,436 | 100.0% | 38 | Y | Y | - |
| `rajgokal` | core_protocol | Y | 2,651 | 2,651 | 100.0% | 14 | Y | Y | - |
| `calilyliu` | core_protocol | Y | 2,826 | 2,826 | 100.0% | 15 | Y | Y | - |
| `vibhu` | core_protocol | Y | 2,670 | 2,670 | 100.0% | 14 | Y | Y | - |
| `0xMert_` | defi_mev | N | n/a | 0 | n/a | 0 | N | N | user not found |
| `weremeow` | defi_mev | Y | 1,496 | 1,496 | 100.0% | 8 | Y | Y | - |
| `cindyleowtt` | defi_mev | Y | 1,580 | 1,580 | 100.0% | 8 | Y | Y | - |
| `buffalu__` | defi_mev | Y | 6,035 | 6,035 | 100.0% | 31 | Y | Y | - |
| `armaniferrante` | defi_mev | Y | 4,529 | 4,529 | 100.0% | 23 | Y | Y | - |
| `metaproph3t` | defi_mev | Y | 2,117 | 2,117 | 100.0% | 11 | Y | Y | - |
| `0xIchigo` | research_funds | Y | 2,509 | 2,509 | 100.0% | 13 | Y | Y | - |
| `tarunchitra` | research_funds | Y | 7,451 | 7,451 | 100.0% | 38 | Y | Y | - |
| `KyleSamani` | research_funds | Y | 5,894 | 5,894 | 100.0% | 30 | Y | Y | - |
| `Austin_Federa` | research_funds | Y | 2,554 | 2,554 | 100.0% | 13 | Y | Y | - |
| `SolanaLegend` | research_funds | Y | 4,753 | 4,753 | 100.0% | 24 | Y | Y | - |

Followings fetched: 54,501 of 54,503 reported; 32,317 unique accounts in the graph; duplicates dropped: 0; unparsed records: 0. Gaps between reported and fetched can come from deactivated or suspended accounts that the list endpoint omits; this pull cannot distinguish that from API truncation.

## Overlap distribution and tiers

| followed by at least | accounts | of which eligible (not mega / spam / low-activity) |
|---|---|---|
| 2 anchors | 9,061 | 8,025 |
| 3 anchors | 4,681 | 4,138 |
| 4 anchors | 2,834 | 2,496 |
| 5 anchors | 1,836 | 1,607 |
| 7 anchors | 879 | 765 |
| 10 anchors | 278 | 244 |

| tier | accounts |
|---|---|
| `tier_1_core_insider` | 1,607 |
| `tier_2_strong_insider` | 2,531 |
| `tier_3_watch` | 24,105 |
| `excluded_mega_or_noise` | 4,074 |

Flags (overlapping): mega (> 500,000 followers) 1,280; low activity (< 100 posts) 2,802; spam bio 12.

## Top 40 discovered smart-money insiders (seed anchors excluded)

score = (overlap + (pillars - 1) + 2 x selectivity + crypto-bio) x 0.25 if mega x 0 if spam / low-activity; selectivity = overlap / log10(max(followers, 100)). Mega accounts always rank below eligible accounts.

| # | handle | name | followers | overlap | pillars | tier | bio | score |
|---|---|---|---|---|---|---|---|---|
| 1 | `platis_e` | Ellie 🥷 / eventninja.sol | 7,146 | 14 | 3 | tier_1 | 🇺🇸/acc / Events Ninja at @SolanaFndn / 🪄 behind @hackerhouses and @SolanaEvents Formally … | 24.27 |
| 2 | `bennybitcoins` | BEN SPARANG◎ | 17,308 | 14 | 3 | tier_1 | prev. @Solana Foundation / Positive Sum Games | 23.61 |
| 3 | `mattytay` | mattytay | 21,695 | 14 | 3 | tier_1 | onchain financier @colosseum | 23.46 |
| 4 | `brian_smith_0` | Brian | 6,219 | 14 | 3 | tier_1 | Accelerator @JitoFDN | 23.38 |
| 5 | `tamgros` | Matt Sorg 🍨 | 4,217 | 13 | 3 | tier_1 | VP of technology@Solana Foundation. Former @riotgames @unitygames. Founder Concha labs, K… | 23.17 |
| 6 | `gizmothegizzer` | Anna / Perena | 11,321 | 14 | 3 | tier_1 | Dirtbag climber Founder https://t.co/K3UolvPlvA & https://t.co/aUYYfg3xPF | 22.91 |
| 7 | `SimkinStepan` | stepan | 12,287 | 14 | 3 | tier_1 | CEO @multisig, taking global businesses higher @altitude | 22.85 |
| 8 | `jarxiao` | Jarry Xiao | 12,597 | 14 | 3 | tier_1 | architecting @PhoenixTrade / co-founder @ellipsis_labs | 22.83 |
| 9 | `ramzyyalii` | Ramzy | 7,874 | 13 | 3 | tier_1 | Frontier Trader | 22.67 |
| 10 | `trentdotsol` | trent.sol | 9,648 | 13 | 3 | tier_1 | chief curmudgeon @anza_xyz. fmr head of curmudgeon ops @solanalabs that sounds like a nic… | 22.53 |
| 11 | `therealchaseeb` | chase | 122,028 | 14 | 3 | tier_1 | accelerating founders @SolanaFndn // memequant and culture shaman // Mentor @SuperteamBla… | 22.50 |
| 12 | `smyyguy` | Dan Smith | 20,867 | 14 | 3 | tier_1 | product @blockworks | 22.48 |
| 13 | `jnwng` | jon wong | 11,223 | 13 | 3 | tier_1 | co-founder @5x5_collective, advisor @solanafndn prev: @southpkcommons @CourseraEng living… | 22.42 |
| 14 | `edgarpavlovsky` | edgar | 29,019 | 14 | 3 | tier_1 | founder @aernata (yc p26) / @mtndao, ex @uber @goldmansachs | 22.27 |
| 15 | `ann_droo` | Andrew | 4,407 | 13 | 3 | tier_1 | Trial but mostly error. Protocol Specialist @Coinbase. | 22.13 |
| 16 | `niteshnath` | Nitesh | 4,934 | 13 | 3 | tier_1 | CEO @DFlow tweets/opinions my own | 22.04 |
| 17 | `baalazamon` | bartosz /🧊 | 23,095 | 13 | 3 | tier_1 | Co-founder & CEO at @cubexch. Your trades, your crypto 🧊 | 21.96 |
| 18 | `kashdhanda` | kash | 52,485 | 14 | 3 | tier_1 | cat-herder @jupiterexchange // sherpa-emeritus @superteam | 21.93 |
| 19 | `sssionggg` | ⚔️ SIONG | 24,478 | 13 | 3 | tier_1 | run @gumonchain | 21.92 |
| 20 | `akshaybd` | Akshay BD | 54,704 | 14 | 3 | tier_1 | expert at comparing apples to oranges | 21.91 |
| 21 | `jacobvcreech` | Jacob Creech | 25,528 | 13 | 3 | tier_1 | VP Tech @ Solana Foundation | 21.90 |
| 22 | `alessandrod` | Alessandro Decina | 6,440 | 13 | 3 | tier_1 | - | 21.83 |
| 23 | `0xrwu` | Richard Wu | 30,066 | 13 | 3 | tier_1 | Building onchain trading @coinbase founder @tensor_hq @VECTORDOTFUN (acq'd by @coinbase) | 21.81 |
| 24 | `aajxbt` | Anders | 7,916 | 13 | 3 | tier_1 | @jito | 21.67 |
| 25 | `dj_d_sol` | Kevin 🇺🇦 | 3,983 | 12 | 3 | tier_1 | burning tokens. prev: cofounded @temporal_xyz, traded options @citsecurities | 21.67 |
| 26 | `0xdirichlet` | Arnold Lee | 8,575 | 13 | 3 | tier_1 | cofounder @sphere_labs & core contributor @sphere / if it’s any good, everyone will dismi… | 21.61 |
| 27 | `segfaultdoctor` | seg | 9,547 | 13 | 3 | tier_1 | outside @jito_labs @ThePortMiami | 21.53 |
| 28 | `knimkar` | Kuleen ◎ | 4,853 | 12 | 3 | tier_1 | PM for liquid portfolio @anagramxyz Prev: Diplomat @SolanaFndn I write sometimes at https… | 21.51 |
| 29 | `0xdoug` | Doug Colkitt | 55,538 | 13 | 3 | tier_1 | Founder @slx_fi Founding contributor @fogo Ex: Quant | 21.48 |
| 30 | `MacroMate8` | Seraphim | 58,284 | 13 | 3 | tier_1 | “Head of Taking Risk” @joinfrontier Special Situations at @SolanaFndn | 21.46 |
| 31 | `brianlong` | Brian Long / Devil's Advocate | 6,657 | 12 | 3 | tier_1 | I write limericks and make Blockchains work better. #Solana #LeanStartup #Cycling | 21.28 |
| 32 | `joemccann` | Joe McCann | 108,434 | 13 | 3 | tier_1 | Macro, flows, vol & AI. Quick takes, real charts. 3x Founder · Trader · Investor 👇🏼 | 21.16 |
| 33 | `DanPaul000` | Dan Albert | 7,962 | 12 | 3 | tier_1 | Board Member & Village Elder @SolanaFndn. Try new things, be kind to people. | 21.15 |
| 34 | `therealricoy` | Kevin Ricoy ⚪️⬛️ (art//acc) | 8,303 | 12 | 3 | tier_1 | dark horse @thiswkincrypto @ALL_ecosystem @flipcash // prev: @Kik, @SolanaFndn // comedy,… | 21.12 |
| 35 | `LoganJastremski` | Logan Jastremski | 17,723 | 13 | 3 | tier_1 | Cofounder & Managing Partner @FrictionlessVC · Host of the Frictionless podcast · Formerl… | 21.12 |
| 36 | `aliquotchris` | Chris / Leap | 8,679 | 12 | 3 | tier_1 | @leapxyz / prev. founder, @saydialect (acq. by @solanalabs) / “the fact is the sweetest d… | 21.09 |
| 37 | `MaxResnick` | Max Resnick | 18,967 | 13 | 3 | tier_1 | Artisanal magic state cultivation and distillation | 21.08 |
| 38 | `crispheaney` | lil perp | 9,745 | 12 | 3 | tier_1 | surfing the singularity / @scr_wtf | 21.02 |
| 39 | `_austbot` | austbot | 3,060 | 12 | 3 | tier_1 | Follower of Jesus Christ. https://t.co/DjWsi017gs Ex Metaplex, Das Api, Bonsol, Swig, Bre… | 20.89 |
| 40 | `y2kappa` | Marius / Kamino | 12,122 | 12 | 3 | tier_1 | cofounder @kamino / @solana bear market survivor / prev @Bloomberg / views are my own | 20.88 |

## 3-season historical depth and volume probe

Stream 1: top 30 eligible accounts (0 of them seed anchors), 15 per `from:` query, 48h per slice, max 10 pages per batch. Page-capped batches use a censoring-corrected rate (tweets / hours from oldest tweet to window end).

| slice | window (UTC) | tweets | oldest tweet | newest tweet | capped batches | tweets/account/day | spam share | retweet share | reply share | authors |
|---|---|---|---|---|---|---|---|---|---|---|
| train_start | 2025-12-01T18:00:00Z -> 2025-12-03T18:00:00Z | 274 | 2025-12-01T18:22:14Z | 2025-12-03T17:43:10Z | 0/2 | 4.57 | 1.5% | 0.0% | 71.9% | 26 |
| mid_train | 2026-03-16T04:00:00Z -> 2026-03-18T04:00:00Z | 205 | 2026-03-16T04:03:33Z | 2026-03-18T03:59:49Z | 0/2 | 3.42 | 0.0% | 0.0% | 62.4% | 19 |
| late_train | 2026-06-28T15:00:00Z -> 2026-06-30T15:00:00Z | 197 | 2026-06-28T15:55:14Z | 2026-06-30T14:57:40Z | 0/2 | 3.28 | 0.5% | 0.0% | 66.5% | 21 |

Stream 2: wide `$SOL` crowd, first hour of each slice, max 5 pages.

| slice | hour start | tweets | oldest tweet | newest tweet | page cap hit | est. tweets/hour | spam share | 4+ cashtags | duplicate text | retweet share | authors | top author |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| train_start | 2025-12-01T18:00:00Z | 100 | 2025-12-01T18:36:33Z | 2025-12-01T18:59:59Z | Y | 256 | 1.0% | 3.0% | 0.0% | 0.0% | 95 | 3.0% |
| mid_train | 2026-03-16T04:00:00Z | 100 | 2026-03-16T04:41:49Z | 2026-03-16T04:59:52Z | Y | 330 | 7.0% | 4.0% | 0.0% | 0.0% | 81 | 4.0% |
| late_train | 2026-06-28T15:00:00Z | 100 | 2026-06-28T15:02:35Z | 2026-06-28T15:59:38Z | Y | 104 | 2.0% | 4.0% | 0.0% | 0.0% | 95 | 3.0% |

Train-start depth: the oldest Stream 1 tweet is 22 minutes after `train` start (2025-12-01T18:22:14Z). Tweets returned outside a requested window across all slices: 0.

## Projected 1-year TASK_10 budget

`tweets = rate x hours`; 15 credits per tweet; $1 = 100,000 credits. Account cohorts take the top-N eligible accounts and apply the probe cohort's per-account rate (min / mean / max across the slices). Excludes 15-credit minimum charges on empty pages and any retries.

### binance (train-48h -> test end): 8,477 hours

| cohort | accounts | scenario | tweets/hour | tweets | credits | USD |
|---|---|---|---|---|---|---|
| Top 100 | 100 | min | 13.7 | 115,970 | 1,739,551 | $17.40 |
| Top 100 | 100 | mean | 15.6 | 132,649 | 1,989,740 | $19.90 |
| Top 100 | 100 | max | 19.0 | 161,298 | 2,419,477 | $24.19 |
| Top 150 | 150 | min | 20.5 | 173,955 | 2,609,327 | $26.09 |
| Top 150 | 150 | mean | 23.5 | 198,974 | 2,984,610 | $29.85 |
| Top 150 | 150 | max | 28.5 | 241,948 | 3,629,216 | $36.29 |
| Top 250 | 250 | min | 34.2 | 289,925 | 4,348,878 | $43.49 |
| Top 250 | 250 | mean | 39.1 | 331,623 | 4,974,351 | $49.74 |
| Top 250 | 250 | max | 47.6 | 403,246 | 6,048,693 | $60.49 |
| All tier_1_core_insider | 1607 | min | 219.8 | 1,863,639 | 27,954,585 | $279.55 |
| All tier_1_core_insider | 1607 | mean | 251.5 | 2,131,675 | 31,975,126 | $319.75 |
| All tier_1_core_insider | 1607 | max | 305.8 | 2,592,066 | 38,880,997 | $388.81 |
| Wide crowd stratified (20/h, optional) | - | fixed | 20.0 | 169,540 | 2,543,100 | $25.43 |
| Wide crowd uncensored (reference) | - | min | 104.5 | 885,840 | 13,287,605 | $132.88 |
| Wide crowd uncensored (reference) | - | mean | 230.1 | 1,950,657 | 29,259,862 | $292.60 |
| Wide crowd uncensored (reference) | - | max | 330.0 | 2,797,177 | 41,957,654 | $419.58 |

### full (train-48h -> chainlink end): 8,807 hours

| cohort | accounts | scenario | tweets/hour | tweets | credits | USD |
|---|---|---|---|---|---|---|
| Top 100 | 100 | min | 13.7 | 120,485 | 1,807,270 | $18.07 |
| Top 100 | 100 | mean | 15.6 | 137,813 | 2,067,199 | $20.67 |
| Top 100 | 100 | max | 19.0 | 167,578 | 2,513,665 | $25.14 |
| Top 150 | 150 | min | 20.5 | 180,727 | 2,710,905 | $27.11 |
| Top 150 | 150 | mean | 23.5 | 206,720 | 3,100,798 | $31.01 |
| Top 150 | 150 | max | 28.5 | 251,366 | 3,770,497 | $37.70 |
| Top 250 | 250 | min | 34.2 | 301,212 | 4,518,174 | $45.18 |
| Top 250 | 250 | mean | 39.1 | 344,533 | 5,167,997 | $51.68 |
| Top 250 | 250 | max | 47.6 | 418,944 | 6,284,161 | $62.84 |
| All tier_1_core_insider | 1607 | min | 219.8 | 1,936,188 | 29,042,826 | $290.43 |
| All tier_1_core_insider | 1607 | mean | 251.5 | 2,214,659 | 33,219,882 | $332.20 |
| All tier_1_core_insider | 1607 | max | 305.8 | 2,692,973 | 40,394,590 | $403.95 |
| Wide crowd stratified (20/h, optional) | - | fixed | 20.0 | 176,140 | 2,642,100 | $26.42 |
| Wide crowd uncensored (reference) | - | min | 104.5 | 920,325 | 13,804,877 | $138.05 |
| Wide crowd uncensored (reference) | - | mean | 230.1 | 2,026,594 | 30,398,916 | $303.99 |
| Wide crowd uncensored (reference) | - | max | 330.0 | 2,906,068 | 43,591,017 | $435.91 |

## Caveats

- The follow graph and profile fields are a snapshot taken at `fetched_at`, after every split window. Applying it to historical tweets is a selection look-ahead (who anchors follow, and follower counts, were not knowable at `train` time), even though no price or outcome enters the ranking.
- Per-account rates come from the highest-ranked accounts and are likely not representative of lower ranks.
- Historical search only returns tweets that still exist; deletions and suspensions bias older slices.
- Three 48h slices (and three 1h crowd slices) are a calibration sample, not a seasonal census.

## Go / no-go

**CONDITIONAL.**

- [x] both streams return tweets inside the train-start slice
- [x] all 3 seasonal slices returned data without query errors
- [ ] anchors verified: 14/15
- [x] verified anchors with cursor exhausted and >= 95% of reported followings: 14/14
- [x] tier_1 + tier_2 insiders: 4138 (need >= 100)

GO if every check passes; NO-GO if train-start depth is unproven; otherwise CONDITIONAL. Cost is not part of the verdict; the Architect makes the final call.

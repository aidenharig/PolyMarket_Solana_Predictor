> ARCHIVED — Historical record from Phase 1A.

# Financial Baseline Audit

Source: `data/processed/sol_financial_baseline.csv` (3,253 rows) | generated 2026-11-23 14:41 | read-only audit (Task 03B)

## 1. Schema & Data Integrity

| index | dtype | nulls | n_unique |
|---|---|---|---|
| market_id | int64 | 0 | 3253 |
| question | str | 0 | 3196 |
| endDate | datetime64[us, UTC] | 0 | 219 |
| outcome | int64 | 0 | 2 |
| Timestamp | datetime64[us, UTC] | 0 | 217 |
| Open | float64 | 0 | 207 |
| High | float64 | 0 | 208 |
| Low | float64 | 0 | 211 |
| Close | float64 | 0 | 212 |
| Volume | float64 | 0 | 217 |
| candle_close_time | datetime64[us, UTC] | 0 | 217 |
| time_gap | str | 0 | 4 |

| check | result |
|---|---|
| market_id unique | PASS |
| no nulls in any column | PASS |
| outcome in {0,1} | PASS |
| OHLC all > 0 | PASS |
| High >= max(Open,Close) | PASS |
| Low <= min(Open,Close) | PASS |
| High >= Low | PASS |
| Volume > 0 (no zero-volume candles) | PASS |
| Volume has no negatives | PASS |
| candle_close_time == Timestamp + 1h | PASS |
| time_gap == endDate - candle_close_time | PASS |
| time_gap >= 0 (no look-ahead) | PASS |
| time_gap <= 65 min | PASS |
| Timestamps on exact hour boundary | PASS |
| no duplicate (question,endDate) rows | FAIL |

Zero-volume candles: **0** | zero/negative prices: **0** | duplicate (question,endDate): **57**

| index | count | mean | std | min | 25% | 50% | 75% | max |
|---|---|---|---|---|---|---|---|---|
| Open | 3253.0 | 102.706 | 11.87 | 70.78 | 95.74 | 103.29 | 110.31 | 122.05 |
| High | 3253.0 | 103.199 | 11.915 | 71.48 | 96.54 | 103.6 | 110.69 | 122.3 |
| Low | 3253.0 | 102.125 | 11.841 | 70.25 | 95.68 | 102.64 | 109.38 | 121.57 |
| Close | 3253.0 | 102.627 | 11.895 | 70.91 | 96.07 | 102.95 | 110.44 | 121.88 |
| Volume | 3253.0 | 125201.981 | 92435.581 | 12725.464 | 62924.147 | 101117.682 | 149154.65 | 546481.125 |

Unique candles referenced: **217** of 2,160 hourly candles fetched.
**`time_gap` distribution (minutes):**
| index | minutes |
|---|---|
| min | 0.0 |
| median | 0.0 |
| p95 | 0.0 |
| max | 59.0 |

**`time_gap` value counts:**
| gap | rows |
|---|---|
| 0 days 00:00:00 | 3215 |
| 0 days 00:59:00 | 34 |
| 0 days 00:30:00 | 3 |
| 0 days 00:30:54 | 1 |

Date coverage (endDate): **2026-08-20 16:00:00+00:00** -> **2026-11-17 17:00:00+00:00** (89 days). Candle coverage: 2026-08-20 15:00:00+00:00 -> 2026-11-17 16:00:00+00:00.
**endDate time-of-day (UTC):**
| endDate | rows |
|---|---|
| 16:00 | 1607 |
| 04:00 | 1004 |
| 17:00 | 374 |
| 05:00 | 215 |
| 03:59 | 31 |
| 15:00 | 6 |
| 00:00 | 5 |
| 17:30 | 3 |
| 23:59 | 2 |
| 11:00 | 1 |
| 13:00 | 1 |
| 09:00 | 1 |
| 15:30 | 1 |
| 14:00 | 1 |
| 04:59 | 1 |

**endDate time-of-day by month (shows the DST 16:00 -> 17:00 UTC shift of the noon-ET resolution):**
| month | 00:00 | 03:59 | 04:00 | 04:59 | 05:00 | 09:00 | 11:00 | 13:00 | 14:00 | 15:00 | 15:30 | 16:00 | 17:00 | 17:30 | 23:59 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-08 | 0 | 0 | 141 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 264 | 0 | 0 | 0 |
| 2026-09 | 0 | 13 | 395 | 0 | 0 | 1 | 1 | 1 | 0 | 4 | 0 | 660 | 0 | 1 | 1 |
| 2026-10 | 2 | 17 | 422 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 682 | 0 | 0 | 1 |
| 2026-11 | 3 | 1 | 46 | 1 | 215 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 374 | 2 | 0 |

**Class balance:** YES=772 (23.7%), NO=2481 (76.3%)

## 2. Contract Taxonomy & Question Templates

Distinct normalized templates: **41** (dollar figures -> `$X`, dates -> `<DATE>`/`<DATERANGE>`/`<MONTH>`).
**Bucket summary (100% accounting):**
| bucket | rows | yes | no | pct_of_total | yes_rate_% |
|---|---|---|---|---|---|
| Directional Up/Down | 0 | 0 | 0 | 0.0 | nan |
| Price Strike / Threshold | 2389 | 656 | 1733 | 73.44 | 27.5 |
| Price Range / Bracket | 810 | 90 | 720 | 24.9 | 11.1 |
| Non-Price Solana Events | 6 | 0 | 6 | 0.18 | 0.0 |
| Regex False Positives | 48 | 26 | 22 | 1.48 | 54.2 |
| TOTAL | 3253 | 772 | 2481 | 100.0 | 23.7 |

Accounting check: 3,253 / 3,253 rows -> **PASS**
**Sub-type breakdown:**
| bucket | subtype | rows | yes | no | yes_rate_% | pct_of_total |
|---|---|---|---|---|---|---|
| Price Strike / Threshold | settle ABOVE strike on date | 1080 | 474 | 606 | 43.9 | 33.2 |
| Price Strike / Threshold | touch DOWN to strike within window | 611 | 91 | 520 | 14.9 | 18.78 |
| Price Strike / Threshold | touch UP to strike within window | 608 | 91 | 517 | 15.0 | 18.69 |
| Price Strike / Threshold | settle BELOW strike on date | 90 | 0 | 90 | 0.0 | 2.77 |
| Price Range / Bracket | between $X and $Y | 810 | 90 | 720 | 11.1 | 24.9 |
| Non-Price Solana Events | ecosystem/other | 6 | 0 | 6 | 0.0 | 0.18 |
| Regex False Positives | non-Solana-asset match on 'sol'/'solana' | 48 | 26 | 22 | 54.2 | 1.48 |


#### Directional Up/Down — 0 rows (0.00%), YES 0 / NO 0
No rows. (No hourly/15m/4h/24h 'Up or Down' contracts survived the regex + 90-day filter; see section 4.)

#### Price Strike / Threshold — 2,389 rows (73.44%), YES 656 / NO 1733
Templates:
| index | template | rows | yes | yes_rate_% |
|---|---|---|---|---|
| 0 | Will the price of Solana be above $X on <DATE>? | 990 | 474 | 47.9 |
| 1 | Will Solana dip to $X on <DATE>? | 445 | 48 | 10.8 |
| 2 | Will Solana reach $X on <DATE>? | 445 | 47 | 10.6 |
| 3 | Will Solana dip to $X <DATERANGE>? | 117 | 23 | 19.7 |
| 4 | Will Solana reach $X <DATERANGE>? | 114 | 22 | 19.3 |
| 5 | Will the price of Solana be greater than $X on <DATE>? | 90 | 0 | 0.0 |
| 6 | Will the price of Solana be less than $X on <DATE>? | 90 | 0 | 0.0 |
| 7 | Will Solana dip to $X in <MONTH>? | 49 | 20 | 40.8 |
| 8 | Will Solana reach $X in <MONTH>? | 47 | 22 | 46.8 |
| 9 | Will Solana hit $X by <DATE>? | 2 | 0 | 0.0 |

Representative raw examples:
- `Will the price of Solana be above $130 on September 30?` -> outcome=0 (endDate 2026-09-30 16:00 UTC)
- `Will the price of Solana be above $100 on September 1?` -> outcome=1 (endDate 2026-09-01 16:00 UTC)
- `Will the price of Solana be above $105 on November 11?` -> outcome=0 (endDate 2026-11-11 17:00 UTC)

#### Price Range / Bracket — 810 rows (24.90%), YES 90 / NO 720
Templates:
| index | template | rows | yes | yes_rate_% |
|---|---|---|---|---|
| 0 | Will the price of Solana be between $X and $X on <DATE>? | 810 | 90 | 11.1 |

Representative raw examples:
- `Will the price of Solana be between $90 and $100 on October 9?` -> outcome=0 (endDate 2026-10-09 16:00 UTC)
- `Will the price of Solana be between $110 and $120 on November 15?` -> outcome=0 (endDate 2026-11-15 17:00 UTC)
- `Will the price of Solana be between $80 and $90 on October 29?` -> outcome=0 (endDate 2026-10-29 16:00 UTC)

#### Non-Price Solana Events — 6 rows (0.18%), YES 0 / NO 6
Templates:
| index | template | rows | yes | yes_rate_% |
|---|---|---|---|---|
| 0 | Will Solana be the best performing coin the week of <DATE>? | 5 | 0 | 0.0 |
| 1 | Solana all time high by <DATE>? | 1 | 0 | 0.0 |

Representative raw examples:
- `Will Solana be the best performing coin the week of October 26?` -> outcome=0 (endDate 2026-11-02 00:00 UTC)
- `Will Solana be the best performing coin the week of November 9?` -> outcome=0 (endDate 2026-11-16 00:00 UTC)
- `Solana all time high by September 30, 2026?` -> outcome=0 (endDate 2026-10-01 03:59 UTC)

#### Regex False Positives — 48 rows (1.48%), YES 26 / NO 22
Templates:
| index | template | rows | yes | yes_rate_% |
|---|---|---|---|---|
| 0 | Will the next OpenAI GPT Sol model be released on <DATE>? | 13 | 0 | 0.0 |
| 1 | Next OpenAI GPT Sol (<N>.<N>+) released by <DATE>? | 7 | 6 | 85.7 |
| 2 | Will Min-Sol Kim finish in the Top <N> at the <N> BMW Ladies Championship? | 3 | 3 | 100.0 |
| 3 | Ankara: Completed Match: Solana Sierra vs Deniz Dilek | 1 | 1 | 100.0 |
| 4 | W<N> Cipolletti, Main Draw: Completed Match: Sol Ailin Larraya Guidi vs Ana Victoria Gobbi Monllau | 1 | 1 | 100.0 |
| 5 | Will the next OpenAI GPT Sol model be released on or prior to <DATE>? | 1 | 1 | 100.0 |
| 6 | Will Sol Zanetti win the next Jean-Lesage Quebec National Assembly election? | 1 | 1 | 100.0 |
| 7 | Will Sol Zanetti be the next Premier of Quebec following the <N> Quebec general election? | 1 | 0 | 0.0 |
| 8 | Will Min-Sol Kim win the <N> BMW Ladies Championship? | 1 | 0 | 0.0 |
| 9 | Will Min-Sol Kim lead the <N> BMW Ladies Championship following the third round? | 1 | 0 | 0.0 |
| 10 | Will Min-Sol Kim lead the <N> BMW Ladies Championship following the second round? | 1 | 0 | 0.0 |
| 11 | Will Min-Sol Kim lead the <N> BMW Ladies Championship following the first round? | 1 | 0 | 0.0 |
| 12 | Will Mackenzie Sol advance to the Semifinals or Finals of AGT Season <N> during the Quarterfinals? | 1 | 0 | 0.0 |
| 13 | W<N> Trelew, Main Draw: Completed Match: Sol Ailin Larraya Guidi vs Maria Florencia Urrutia | 1 | 1 | 100.0 |
| 14 | US Open WTA: Completed Match: Elina Svitolina vs Solana Sierra | 1 | 1 | 100.0 |
| 15 | Cali: Completed Match: Leyre Romero Gormaz vs Solana Sierra | 1 | 1 | 100.0 |
| 16 | US Open Juniors, Girls: Completed Match: Sol Larraya Guidi vs Natalie Kha | 1 | 1 | 100.0 |
| 17 | US Open Juniors, Girls: Completed Match: Sol Larraya Guidi vs Mariia Makarova | 1 | 1 | 100.0 |
| 18 | US Open Juniors, Girls: Completed Match: Sol Larraya Guidi vs Ilary Pistola | 1 | 1 | 100.0 |
| 19 | Sao Paulo Open: Completed Match: Suzan Lamens vs Solana Sierra | 1 | 1 | 100.0 |
| 20 | Sao Paulo Open: Completed Match: Cadence Brace vs Solana Sierra | 1 | 1 | 100.0 |
| 21 | Next GPT Sol (<N>.<N>+) released by <DATE>? | 1 | 0 | 0.0 |
| 22 | M<N> Plaisir + H, Qualifying: Completed Match: VALERE SOL-COMBES vs Pablo Trochu | 1 | 1 | 100.0 |
| 23 | Curitiba: Completed Match: Justina Gonzalez vs Solana Sierra | 1 | 1 | 100.0 |
| 24 | Curitiba: Completed Match: Julia Riera vs Solana Sierra | 1 | 1 | 100.0 |
| 25 | Curitiba: Completed Match: Gabriela Ce vs Solana Sierra | 1 | 1 | 100.0 |
| 26 | Cali: Completed Match: Selena Janicijevic vs Solana Sierra | 1 | 1 | 100.0 |
| 27 | Will there be no next OpenAI GPT Sol model release by <DATE>? | 1 | 0 | 0.0 |

Representative raw examples:
- `Next OpenAI GPT Sol (5.7+) released by September 24, 2026?` -> outcome=1 (endDate 2026-09-25 03:59 UTC)
- `Will the next OpenAI GPT Sol model be released on September 25, 2026?` -> outcome=0 (endDate 2026-09-26 03:59 UTC)
- `Will the next OpenAI GPT Sol model be released on September 30, 2026?` -> outcome=0 (endDate 2026-10-01 03:59 UTC)

**All Regex False Positive rows (complete list):**
| market_id | question | outcome |
|---|---|---|
| 4761827 | Ankara: Completed Match: Solana Sierra vs Deniz Dilek | 1 |
| 6604855 | Cali: Completed Match: Leyre Romero Gormaz vs Solana Sierra | 1 |
| 6553827 | Cali: Completed Match: Selena Janicijevic vs Solana Sierra | 1 |
| 6326285 | Curitiba: Completed Match: Gabriela Ce vs Solana Sierra | 1 |
| 6402183 | Curitiba: Completed Match: Julia Riera vs Solana Sierra | 1 |
| 6227405 | Curitiba: Completed Match: Justina Gonzalez vs Solana Sierra | 1 |
| 4257522 | M25 Plaisir + H, Qualifying: Completed Match: VALERE SOL-COMBES vs Pablo Trochu | 1 |
| 6025201 | Next GPT Sol (6.2+) released by November 15, 2026? | 0 |
| 3592095 | Next OpenAI GPT Sol (5.7+) released by August 31, 2026? | 0 |
| 3592096 | Next OpenAI GPT Sol (5.7+) released by October 31, 2026? | 1 |
| 4816361 | Next OpenAI GPT Sol (5.7+) released by September 22, 2026? | 1 |
| 4816363 | Next OpenAI GPT Sol (5.7+) released by September 23, 2026? | 1 |
| 4816362 | Next OpenAI GPT Sol (5.7+) released by September 24, 2026? | 1 |
| 4822896 | Next OpenAI GPT Sol (5.7+) released by September 27, 2026? | 1 |
| 3668503 | Next OpenAI GPT Sol (5.7+) released by September 30, 2026? | 1 |
| 4546041 | Sao Paulo Open: Completed Match: Cadence Brace vs Solana Sierra | 1 |
| 4627495 | Sao Paulo Open: Completed Match: Suzan Lamens vs Solana Sierra | 1 |
| 4311676 | US Open Juniors, Girls: Completed Match: Sol Larraya Guidi vs Ilary Pistola | 1 |
| 4354997 | US Open Juniors, Girls: Completed Match: Sol Larraya Guidi vs Mariia Makarova | 1 |
| 4267155 | US Open Juniors, Girls: Completed Match: Sol Larraya Guidi vs Natalie Kha | 1 |
| 3943952 | US Open WTA: Completed Match: Elina Svitolina vs Solana Sierra | 1 |
| 5300797 | W15 Cipolletti, Main Draw: Completed Match: Sol Ailin Larraya Guidi vs Ana Victoria Gobbi Monllau | 1 |
| 5140008 | W15 Trelew, Main Draw: Completed Match: Sol Ailin Larraya Guidi vs Maria Florencia Urrutia | 1 |
| 3561615 | Will Mackenzie Sol advance to the Semifinals or Finals of AGT Season 21 during the Quarterfinals? | 0 |
| 5926734 | Will Min-Sol Kim finish in the Top 10 at the 2026 BMW Ladies Championship? | 1 |
| 5926823 | Will Min-Sol Kim finish in the Top 20 at the 2026 BMW Ladies Championship? | 1 |
| 5926566 | Will Min-Sol Kim finish in the Top 5 at the 2026 BMW Ladies Championship? | 1 |
| 5926909 | Will Min-Sol Kim lead the 2026 BMW Ladies Championship following the first round? | 0 |
| 5927014 | Will Min-Sol Kim lead the 2026 BMW Ladies Championship following the second round? | 0 |
| 5927119 | Will Min-Sol Kim lead the 2026 BMW Ladies Championship following the third round? | 0 |
| 5926365 | Will Min-Sol Kim win the 2026 BMW Ladies Championship? | 0 |
| 2133902 | Will Sol Zanetti be the next Premier of Quebec following the 2026 Quebec general election? | 0 |
| 4042762 | Will Sol Zanetti win the next Jean-Lesage Quebec National Assembly election? | 1 |
| 4823135 | Will the next OpenAI GPT Sol model be released on October 1, 2026? | 0 |
| 4823136 | Will the next OpenAI GPT Sol model be released on October 2, 2026? | 0 |
| 4823138 | Will the next OpenAI GPT Sol model be released on October 3, 2026? | 0 |
| 4823141 | Will the next OpenAI GPT Sol model be released on October 4, 2026? | 0 |
| 4823144 | Will the next OpenAI GPT Sol model be released on October 5, 2026? | 0 |
| 4823121 | Will the next OpenAI GPT Sol model be released on September 23, 2026? | 0 |
| 4823123 | Will the next OpenAI GPT Sol model be released on September 24, 2026? | 0 |
| 4823124 | Will the next OpenAI GPT Sol model be released on September 25, 2026? | 0 |
| 4823126 | Will the next OpenAI GPT Sol model be released on September 26, 2026? | 0 |
| 4823128 | Will the next OpenAI GPT Sol model be released on September 27, 2026? | 0 |
| 4823130 | Will the next OpenAI GPT Sol model be released on September 28, 2026? | 0 |
| 4823132 | Will the next OpenAI GPT Sol model be released on September 29, 2026? | 0 |
| 4823134 | Will the next OpenAI GPT Sol model be released on September 30, 2026? | 0 |
| 4823119 | Will the next OpenAI GPT Sol model be released on or prior to September 22, 2026? | 1 |
| 4823145 | Will there be no next OpenAI GPT Sol model release by October 5, 2026? | 0 |

**Non-Price Solana Event rows (complete list):**
| market_id | question | outcome |
|---|---|---|
| 951217 | Solana all time high by September 30, 2026? | 0 |
| 5912668 | Will Solana be the best performing coin the week of November 2? | 0 |
| 6236191 | Will Solana be the best performing coin the week of November 9? | 0 |
| 5062229 | Will Solana be the best performing coin the week of October 12? | 0 |
| 5311830 | Will Solana be the best performing coin the week of October 19? | 0 |
| 5593486 | Will Solana be the best performing coin the week of October 26? | 0 |


**Label vs. aligned candle Close sanity check (settle-on-date + bracket contracts):**
These contracts resolve on the Binance 1m SOL/USDT close at 12:00 ET, i.e. effectively the aligned candle's close. If alignment and labels are right, `Close` vs strike should reproduce the outcome almost always.
| subtype | rows | agree | agree_% |
|---|---|---|---|
| between $X and $Y | 810 | 810 | 100.0 |
| settle ABOVE strike on date | 1080 | 1080 | 100.0 |
| settle BELOW strike on date | 90 | 90 | 100.0 |

Disagreements: **0** of 1980. Sample (up to 15):
| market_id | question | endDate | Close | outcome | implied |
|---|---|---|---|---|---|

Touch contracts already satisfied at aligned Close (reach: strike <= Close; dip: strike >= Close): reach 48 rows (YES rate 100.0%), dip 47 rows (YES rate 100.0%).
**Strike distance from spot at alignment (|strike/Close - 1| in %):**
| index | abs_% |
|---|---|
| count | 3199.0 |
| mean | 20.71 |
| std | 16.78 |
| min | 0.01 |
| 50% | 16.65 |
| 90% | 43.4 |
| 99% | 71.65 |
| max | 152.74 |


## 3. Duplicate `endDate` Cluster Analysis

Unique `endDate` timestamps: **219** across 3,253 rows (mean 14.85 markets/timestamp).
| index | markets_per_timestamp |
|---|---|
| count | 219.0 |
| mean | 14.85 |
| std | 9.17 |
| min | 1.0 |
| 50% | 10.0 |
| 75% | 22.0 |
| 90% | 22.0 |
| 95% | 27.0 |
| 99% | 32.64 |
| max | 49.0 |

**Markets-per-timestamp histogram:**
| count | timestamps | rows_covered |
|---|---|---|
| 1 | 33 | 33 |
| 2 | 4 | 8 |
| 3-4 | 2 | 6 |
| 5-9 | 1 | 7 |
| 10-19 | 73 | 730 |
| 20-49 | 106 | 2469 |
| 50+ | 0 | 0 |

Rows sitting in timestamps with 5+ contracts: **3206** (98.6%).
**Top 10 most crowded timestamps:**
| endDate | markets |
|---|---|
| 2026-10-01 04:00:00+00:00 | 49 |
| 2026-11-01 04:00:00+00:00 | 46 |
| 2026-09-01 04:00:00+00:00 | 33 |
| 2026-10-05 04:00:00+00:00 | 31 |
| 2026-10-12 04:00:00+00:00 | 31 |
| 2026-09-21 04:00:00+00:00 | 30 |
| 2026-11-09 05:00:00+00:00 | 29 |
| 2026-09-14 04:00:00+00:00 | 28 |
| 2026-11-02 05:00:00+00:00 | 28 |
| 2026-11-16 05:00:00+00:00 | 28 |

Selected crowded timestamps: **2026-10-01 04:00:00+00:00** (49 contracts) and **2026-08-20 16:00:00+00:00** (22 contracts).

#### endDate = 2026-10-01 04:00:00+00:00  (49 contracts, YES=19, NO=30, candle Close=118.70)
| market_id | question | subtype | outcome |
|---|---|---|---|
| 4052483 | Will Solana dip to $10 in September? | touch DOWN to strike within window | 0 |
| 4052482 | Will Solana dip to $20 in September? | touch DOWN to strike within window | 0 |
| 4052481 | Will Solana dip to $30 in September? | touch DOWN to strike within window | 0 |
| 4052480 | Will Solana dip to $40 in September? | touch DOWN to strike within window | 0 |
| 4052479 | Will Solana dip to $50 in September? | touch DOWN to strike within window | 0 |
| 4052478 | Will Solana dip to $60 in September? | touch DOWN to strike within window | 0 |
| 4052477 | Will Solana dip to $70 in September? | touch DOWN to strike within window | 0 |
| 4052476 | Will Solana dip to $80 in September? | touch DOWN to strike within window | 0 |
| 4052475 | Will Solana dip to $90 in September? | touch DOWN to strike within window | 0 |
| 5146664 | Will Solana dip to $95 on September 30? | touch DOWN to strike within window | 0 |
| 4052474 | Will Solana dip to $100 in September? | touch DOWN to strike within window | 1 |
| 4190842 | Will Solana dip to $100 in September? | touch DOWN to strike within window | 1 |
| 4559030 | Will Solana dip to $100 in September? | touch DOWN to strike within window | 1 |
| 4641304 | Will Solana dip to $100 in September? | touch DOWN to strike within window | 0 |
| 4528302 | Will Solana dip to $100 in September? | touch DOWN to strike within window | 1 |
| 5146663 | Will Solana dip to $100 on September 30? | touch DOWN to strike within window | 0 |
| 4471008 | Will Solana dip to $100 in September? | touch DOWN to strike within window | 1 |
| 5146662 | Will Solana dip to $105 on September 30? | touch DOWN to strike within window | 0 |
| 4797726 | Will Solana dip to $110 in September? | touch DOWN to strike within window | 0 |
| 4689738 | Will Solana dip to $110 in September? | touch DOWN to strike within window | 1 |
| 5146661 | Will Solana dip to $110 on September 30? | touch DOWN to strike within window | 0 |
| 5146660 | Will Solana dip to $115 on September 30? | touch DOWN to strike within window | 0 |
| 4986591 | Will Solana dip to $120 in September? | touch DOWN to strike within window | 1 |
| 4950715 | Will Solana dip to $120 in September? | touch DOWN to strike within window | 1 |
| 4145167 | Will Solana reach $100 in September? | touch UP to strike within window | 1 |
| 4441578 | Will Solana reach $100 in September? | touch UP to strike within window | 1 |
| 4617915 | Will Solana reach $100 in September? | touch UP to strike within window | 1 |
| 4589628 | Will Solana reach $100 in September? | touch UP to strike within window | 1 |
| 4052473 | Will Solana reach $110 in September? | touch UP to strike within window | 1 |
| 4761938 | Will Solana reach $110 in September? | touch UP to strike within window | 1 |
| 4052472 | Will Solana reach $120 in September? | touch UP to strike within window | 1 |
| 5082420 | Will Solana reach $120 in September? | touch UP to strike within window | 1 |
| 5130912 | Will Solana reach $120 in September? | touch UP to strike within window | 1 |
| 5157092 | Will Solana reach $120 in September? | touch UP to strike within window | 1 |
| 5146659 | Will Solana reach $120 on September 30? | touch UP to strike within window | 1 |
| 5146658 | Will Solana reach $125 on September 30? | touch UP to strike within window | 0 |
| 4052471 | Will Solana reach $130 in September? | touch UP to strike within window | 0 |
| 5146657 | Will Solana reach $130 on September 30? | touch UP to strike within window | 0 |
| 5146654 | Will Solana reach $135 on September 30? | touch UP to strike within window | 0 |
| 4052470 | Will Solana reach $140 in September? | touch UP to strike within window | 0 |
| 5146652 | Will Solana reach $140 on September 30? | touch UP to strike within window | 0 |
| 4052469 | Will Solana reach $150 in September? | touch UP to strike within window | 0 |
| 3750514 | Will Solana hit $150 by September 30, 2026? | touch UP to strike within window | 0 |
| 4052468 | Will Solana reach $160 in September? | touch UP to strike within window | 0 |
| 4052467 | Will Solana reach $170 in September? | touch UP to strike within window | 0 |
| 4052466 | Will Solana reach $180 in September? | touch UP to strike within window | 0 |
| 4052465 | Will Solana reach $190 in September? | touch UP to strike within window | 0 |
| 4052464 | Will Solana reach $200 in September? | touch UP to strike within window | 0 |
| 3750520 | Will Solana hit $300 by September 30, 2026? | touch UP to strike within window | 0 |

Per-subtype: touch DOWN to strike within window: n=24, YES=8, strikes 10-120; touch UP to strike within window: n=25, YES=11, strikes 100-300

#### endDate = 2026-08-20 16:00:00+00:00  (22 contracts, YES=7, NO=15, candle Close=87.37)
| market_id | question | subtype | outcome |
|---|---|---|---|
| 3565435 | Will the price of Solana be between $30 and $40 on August 20? | between $X and $Y | 0 |
| 3565437 | Will the price of Solana be between $40 and $50 on August 20? | between $X and $Y | 0 |
| 3565439 | Will the price of Solana be between $50 and $60 on August 20? | between $X and $Y | 0 |
| 3565441 | Will the price of Solana be between $60 and $70 on August 20? | between $X and $Y | 0 |
| 3565443 | Will the price of Solana be between $70 and $80 on August 20? | between $X and $Y | 0 |
| 3565446 | Will the price of Solana be between $80 and $90 on August 20? | between $X and $Y | 1 |
| 3565449 | Will the price of Solana be between $90 and $100 on August 20? | between $X and $Y | 0 |
| 3565450 | Will the price of Solana be between $100 and $110 on August 20? | between $X and $Y | 0 |
| 3565452 | Will the price of Solana be between $110 and $120 on August 20? | between $X and $Y | 0 |
| 3565431 | Will the price of Solana be above $30 on August 20? | settle ABOVE strike on date | 1 |
| 3565432 | Will the price of Solana be above $40 on August 20? | settle ABOVE strike on date | 1 |
| 3565434 | Will the price of Solana be above $50 on August 20? | settle ABOVE strike on date | 1 |
| 3565436 | Will the price of Solana be above $60 on August 20? | settle ABOVE strike on date | 1 |
| 3565438 | Will the price of Solana be above $70 on August 20? | settle ABOVE strike on date | 1 |
| 3565440 | Will the price of Solana be above $80 on August 20? | settle ABOVE strike on date | 1 |
| 3565442 | Will the price of Solana be above $90 on August 20? | settle ABOVE strike on date | 0 |
| 3565444 | Will the price of Solana be above $100 on August 20? | settle ABOVE strike on date | 0 |
| 3565447 | Will the price of Solana be above $110 on August 20? | settle ABOVE strike on date | 0 |
| 3565448 | Will the price of Solana be above $120 on August 20? | settle ABOVE strike on date | 0 |
| 3565453 | Will the price of Solana be greater than $120 on August 20? | settle ABOVE strike on date | 0 |
| 3565451 | Will the price of Solana be above $130 on August 20? | settle ABOVE strike on date | 0 |
| 3565433 | Will the price of Solana be less than $30 on August 20? | settle BELOW strike on date | 0 |

Per-subtype: between $X and $Y: n=9, YES=1, strikes 30-120; settle ABOVE strike on date: n=12, YES=6, strikes 30-130; settle BELOW strike on date: n=1, YES=0, strikes 30-30

**Verdict:** crowded timestamps are multi-rung strike ladders of the *same* underlying price at the *same* resolution instant. Rungs are logically coupled (e.g. 'above $120' YES implies 'above $110' YES; exactly one bracket in a bracket ladder is YES), and all rungs share identical OHLCV features. They are not independent samples.
Bracket-ladder check: 90 timestamps carry bracket contracts; timestamps with exactly one YES bracket: **90**, zero YES: 0, >1 YES: 0 (zero-YES can occur when spot falls outside the listed ladder).

### 3b. Duplicate (question, endDate) Titles — Label Conflicts

**90 rows in 33 (question, endDate) groups share an identical title and endDate** (all are touch contracts). **14 of 33 groups contain conflicting YES/NO labels.** These are *not* data-ingestion duplicates (distinct `market_id`s): Polymarket re-lists the same monthly/weekly touch contract at later dates with an identical title. Spot check against the live Gamma API for 5 of the 'Will Solana dip to $100 in September?' rows: same `endDate` 2026-10-01T04:00:00Z but `startDate` 2026-09-01, 09-03, 09-11, 09-13, 09-14 and slugs ending `-from-september-3`, `-from-september-11`, ... So the effective observation window is [startDate, endDate], which is **absent from the CSV**; the title alone cannot distinguish the contracts, and identical features map to opposite labels.
| question | endDate | n | yes | conflict |
|---|---|---|---|---|
| Will Solana dip to $100 August 31-September 6? | 2026-09-07 04:00:00+00:00 | 2 | 1 | YES |
| Will Solana dip to $100 October 19-25? | 2026-10-26 04:00:00+00:00 | 2 | 2 |  |
| Will Solana dip to $100 October 26-November 1? | 2026-11-02 05:00:00+00:00 | 3 | 3 |  |
| Will Solana dip to $100 September 14-20? | 2026-09-21 04:00:00+00:00 | 2 | 1 | YES |
| Will Solana dip to $100 September 7-13? | 2026-09-14 04:00:00+00:00 | 3 | 3 |  |
| Will Solana dip to $100 in October? | 2026-11-01 04:00:00+00:00 | 5 | 5 |  |
| Will Solana dip to $100 in September? | 2026-10-01 04:00:00+00:00 | 6 | 5 | YES |
| Will Solana dip to $110 October 5-11? | 2026-10-12 04:00:00+00:00 | 3 | 3 |  |
| Will Solana dip to $110 September 14-20? | 2026-09-21 04:00:00+00:00 | 2 | 2 |  |
| Will Solana dip to $110 in October? | 2026-11-01 04:00:00+00:00 | 3 | 3 |  |
| Will Solana dip to $110 in September? | 2026-10-01 04:00:00+00:00 | 2 | 1 | YES |
| Will Solana dip to $120 September 21-27? | 2026-09-28 04:00:00+00:00 | 2 | 2 |  |
| Will Solana dip to $120 September 28-October 4? | 2026-10-05 04:00:00+00:00 | 2 | 1 | YES |
| Will Solana dip to $120 in October? | 2026-11-01 04:00:00+00:00 | 3 | 3 |  |
| Will Solana dip to $120 in September? | 2026-10-01 04:00:00+00:00 | 2 | 2 |  |
| Will Solana dip to $70 November 9-15? | 2026-11-16 05:00:00+00:00 | 2 | 1 | YES |
| Will Solana dip to $90 November 2-8? | 2026-11-09 05:00:00+00:00 | 2 | 2 |  |
| Will Solana dip to $90 in August? | 2026-09-01 04:00:00+00:00 | 2 | 1 | YES |
| Will Solana reach $100 September 14-20? | 2026-09-21 04:00:00+00:00 | 2 | 2 |  |
| Will Solana reach $100 in August? | 2026-09-01 04:00:00+00:00 | 3 | 3 |  |
| Will Solana reach $100 in October? | 2026-11-01 04:00:00+00:00 | 2 | 1 | YES |
| Will Solana reach $100 in September? | 2026-10-01 04:00:00+00:00 | 4 | 4 |  |
| Will Solana reach $110 August 24-30? | 2026-08-31 04:00:00+00:00 | 2 | 1 | YES |
| Will Solana reach $110 October 5-11? | 2026-10-12 04:00:00+00:00 | 2 | 2 |  |
| Will Solana reach $110 in August? | 2026-09-01 04:00:00+00:00 | 2 | 1 | YES |
| Will Solana reach $110 in October? | 2026-11-01 04:00:00+00:00 | 3 | 2 | YES |
| Will Solana reach $110 in September? | 2026-10-01 04:00:00+00:00 | 2 | 2 |  |
| Will Solana reach $120 October 5-11? | 2026-10-12 04:00:00+00:00 | 2 | 1 | YES |
| Will Solana reach $120 September 28-October 4? | 2026-10-05 04:00:00+00:00 | 5 | 5 |  |
| Will Solana reach $120 in October? | 2026-11-01 04:00:00+00:00 | 4 | 3 | YES |
| Will Solana reach $120 in September? | 2026-10-01 04:00:00+00:00 | 4 | 4 |  |
| Will Solana reach $80 November 9-15? | 2026-11-16 05:00:00+00:00 | 2 | 1 | YES |
| Will Solana reach $90 November 2-8? | 2026-11-09 05:00:00+00:00 | 3 | 3 |  |

**Touch contracts are path-dependent:** their label depends on whether price touched the strike at any time in [startDate, endDate], while the aligned candle is the one closing at endDate. For these rows the features at endDate are computed *after* the event may already have resolved (e.g. a dip that occurred on day 3 is already YES), so using the endDate candle as a predictor is look-ahead by construction. Only the settle-on-date contracts (above/less than/greater than/between) are point-in-time labels on the aligned candle (confirmed by the 100% label-vs-Close agreement above).

## 4. Contract Horizon Visibility

**Horizon parseable from `question` (non-false-positive rows):**
| index | horizon_from_title | rows | yes_rate |
|---|---|---|---|
| 0 | single-day settle (on <date>) | 2870 | 23.0 |
| 1 | weekly window (date range in title) | 231 | 19.5 |
| 2 | monthly window (in <Month>) | 96 | 43.8 |
| 3 | weekly (week of <date>) | 5 | 0.0 |
| 4 | deadline (by <date>) | 3 | 0.0 |

**Horizon x sub-type:**
| subtype | deadline (by <date>) | monthly window (in <Month>) | single-day settle (on <date>) | weekly (week of <date>) | weekly window (date range in title) |
|---|---|---|---|---|---|
| between $X and $Y | 0 | 0 | 810 | 0 | 0 |
| ecosystem/other | 1 | 0 | 0 | 5 | 0 |
| settle ABOVE strike on date | 0 | 0 | 1080 | 0 | 0 |
| settle BELOW strike on date | 0 | 0 | 90 | 0 | 0 |
| touch DOWN to strike within window | 0 | 49 | 445 | 0 | 117 |
| touch UP to strike within window | 2 | 47 | 445 | 0 | 114 |

**Findings**

- The CSV retained only: `market_id`, `question`, `endDate`, `outcome` + aligned candle columns. **No `startDate`, `createdAt`, `slug`, `groupItemTitle`, `events`/event ticker, `description`/resolution rule, or `closedTime` were persisted.**
- The *settlement date* can be parsed from the title. Settle-on-date contracts resolve on the Binance 1m SOL/USDT close at 12:00 ET (endDate 16:00 UTC in EDT / 17:00 UTC in EST). Touch (reach/dip/hit) contracts end at midnight ET (endDate 04:00 UTC EDT / 05:00 UTC EST). The endDate time-of-day table above shows both clusters and the DST shift.
- A *contract horizon in the 15m/1h/4h/24h sense cannot be derived from the CSV*: the title carries only the settlement date, not when trading opened. Quick spot check of one market against the live Gamma API (market 3565439, 'between $50 and $60 on August 20'): `startDate = 2026-08-13T16:00:31Z`, `endDate = 2026-08-20T16:00:00Z` -> a **7-day** trading life, i.e. the market was listed a week before resolution. The Gamma record also exposes `slug`, `groupItemTitle` ('50-60'), `events[].ticker/title`, `createdAt`, `closedTime`, `volume`, `liquidity`, and the resolution `description`.
- Consequence for the thesis: **zero contracts are 1-hour or 24-hour direction markets.** Every surviving row is a daily-settle strike/bracket ladder, a weekly/monthly touch (reach/dip) contract, or noise. The original 1h/24h up-or-down framing in ARCHITECTURE.md is not represented in this sample; either a different market family must be targeted (e.g. the 'Solana Up or Down' series, if it exists in the 90-day window under a non-matching title such as 'SOL Up or Down - <time> ET', which the `solana|\bsol\b` regex would match only if the title contains those tokens) or the prediction target must be reframed (e.g. P(Close_T > K) given spot and time-to-expiry).
- Required re-ingest fields to enable horizon logic: `startDate`, `createdAt`, `slug`, `groupItemTitle`, `events[0].ticker`, `closedTime`, `volume`, `liquidity`, `description`.

## 5. Workspace Inventory (Read-Only)

| dir | file | rows | size_bytes | modified |
|---|---|---|---|---|
| data/raw | .gitkeep |  | 0 | 2026-11-13 17:34:02 |
| data/interim | .gitkeep |  | 0 | 2026-11-13 17:34:02 |
| data/interim | sol_financial_baseline.csv | 0 | 64 | 2026-11-17 19:55:40 |
| data/interim | sol_financial_baseline_debug.csv | 8 | 1567 | 2026-11-17 21:06:12 |
| data/processed | .gitkeep |  | 0 | 2026-11-13 17:34:02 |
| data/processed | sol_financial_baseline.csv | 3253 | 624896 | 2026-11-18 01:20:11 |
| data/external | .gitkeep |  | 0 | 2026-11-17 20:49:34 |

Notes for cleanup planning:
- `data/processed/sol_financial_baseline.csv` is the Task 03 output under audit (3,253 rows).
- `data/interim/sol_financial_baseline.csv` is a stale pre-pipeline artifact (header-only) from before Task 01.
- `data/interim/sol_financial_baseline_debug.csv` is the Task 01 debug output from the truncated 8-market run, now obsolete.
- `data/raw/` is empty: the pipeline never persisted the raw API pulls, which breaks the 'raw data is immutable' standard in ARCHITECTURE.md. The re-ingest should write raw Gamma JSON and raw Binance klines here first.
- Nothing was modified or deleted by this audit.

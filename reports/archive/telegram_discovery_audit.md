# Telegram Dark Forest Discovery Audit (Phase 1C, step 1)

- Raw pull: `data/raw/telegram_discovery_raw.json`, fetched_at 2026-12-02T04:45:48Z; read-only (no joins, sends or member lists).
- Lookback: <= 3000 messages or 90 days per seed. Window: 2025-12-01 18:00Z -> 2026-12-01 17:00Z.
- Stop reason: none (completed); FloodWait events: 0.
- Candidates probed: 4 (cap 25); ok: 4; skipped: none.

## Seed groups

| seed | type | members | msgs stored | unique authors | span | oldest msg | reaches 2025-12-01 | recs |
|---|---|---|---|---|---|---|---|---|
| `Pyth_Network` | discussion_group | 9420 | 589 | 104 | 2026-09-03 -> 2026-12-02 | 2021-04-07T08:37:45 | Y | 0 |
| `helius_help` | discussion_group | 1967 | 1332 | 292 | 2026-09-03 -> 2026-12-02 | 2024-11-16T17:30:26 | Y | 0 |
| `raydiumprotocol` | discussion_group | 26161 | 2078 | 320 | 2026-09-03 -> 2026-12-01 | 2021-02-13T15:27:50 | Y | 0 |

Author overlap (distinct non-bot authors in both groups; diagonal = group size):

|  | `Pyth_Network` | `helius_help` | `raydiumprotocol` |
|---|---|---|---|
| `Pyth_Network` | 104 | 0 | 3 |
| `helius_help` | 0 | 292 | 2 |
| `raydiumprotocol` | 3 | 2 | 320 |

Authors in all 3 seeds: 0. Overlap authors (>= 2 seeds): 5; duplicate-text spam flagged: 0; used for citations: 5.

## Top 15 candidate hubs

Broadcast channels and discussion groups are ranked together; the type column separates them.

| rank | hub | type | members | overlap cites (authors) | recs | sol share | spam | msgs/day | oldest msg | reaches start | score |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `raydium` | broadcast_channel | 4164 | 0 (0) | 0 | 0.94 | 0.08 | 0.0 | 2021-02-13 | Y | 0.157 |
| 2 | `RaydiumDeveloperUpdates` | broadcast_channel | 356 | 0 (0) | 0 | 0.71 | 0.05 | 0.1 | n/a | N | 0.010 |
| 3 | `RaydiumTurkey` | discussion_group | 631 | 0 (0) | 0 | 0.02 | 0.00 | 17.9 | 2021-04-09 | Y | 0.006 |
| 4 | `RaydiumChina` | discussion_group | 2159 | 0 (0) | 0 | 0.00 | 0.09 | 4.6 | 2021-06-10 | Y | 0.000 |

## TASK_09 recommendation

Recommended subset: none.
Estimated messages for 365 days across the subset (recent rate x min(365, history), capped): **0** (~0 history calls of 100).

## Go / no-go

**NO-GO.** 0 hubs qualify (on-topic, non-spam, reach 2025-12-01, overlap-cited or recommended); 5 overlap authors.

Rule: GO if >= 3 hubs qualify, CONDITIONAL if 1-2, NO-GO if none. Qualifying = Solana keyword share >= 10%, spam share < 30%, oldest message at or before the window start, and cited by overlap authors or recommended by a seed. The Architect makes the final call.

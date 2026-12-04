# TASK 07 — Phase 1B (Step 1): Farcaster Smart-Money Node & Channel Discovery

## 1. Objective
Build a resilient, two-stage Farcaster discovery pipeline (`src/ingestion/farcaster_node_map.py`) using the Neynar V2 REST API (`https://api.neynar.com`, header `x-api-key: $NEYNAR_API_KEY`) to:
1. Discover candidate Solana / DeFi / crypto-trading Farcaster channels (`channel_id` / `parent_url`) and high-signal users (`power_badge == True` or high Neynar User Score).
2. Score and rank candidate channels by **smart-money signal density** (proportion and volume of casts from quality accounts, Solana relevance, and low spam/bot ratio) rather than raw retail volume.
3. Run a **lightweight historical depth probe** on the top-ranked channels to verify whether cursor pagination reaches back to the locked Phase 1A start date (`2025-12-01T18:00:00Z`) and estimate daily quality-cast volume before committing to a full 1-year scrape in `TASK_08`.

---

## 2. Guardrails & Non-Negotiable Invariants
* **Do Not Touch Phase 1A or Track A Artifacts:** Never modify `data/raw/polymarket_*`, `data/raw/binance_*`, `data/CHECKSUMS.sha256`, `data/processed/*`, or `configs/benchmark_split.json`.
* **Secrets Handling:** Load `NEYNAR_API_KEY` from `.env` via `python-dotenv` (install/pin if not already in `requirements.txt`, or parse `.env` safely) and `os.environ`. Never log, print, or serialize the API key into any output file or error message.
* **Two-Stage Immutability:**
  * Save the raw Neynar discovery responses into `data/raw/farcaster_discovery_raw.json` (with `fetched_at` UTC timestamp; never overwrite without `--force`; atomic temp-file write).
  * Derive `data/interim/farcaster_target_hubs.csv`, `data/interim/farcaster_seed_users.csv`, and `reports/farcaster_discovery_audit.md` deterministically from `data/raw/farcaster_discovery_raw.json` so `--offline` re-processing works with zero network calls.
* **API Resilience & Rate-Limit Respect:**
  * Reuse `src/utils/http.py` (`get_with_backoff`) for exponential backoff on HTTP `429` (honoring `Retry-After`) and `5xx` / transient network errors.
  * Respect Neynar Free-tier RPM ceilings (`GET /v2/farcaster/cast/search`: max 120 RPM; all other endpoints: max 600 RPM) via gentle pacing and strict per-run request caps so discovery stays lightweight (< 250 total API calls).
* **No Selection Leakage:** Rank channels strictly on **domain relevance, account quality, and activity density**—never on correlation with `outcome_up` or SOL price returns.
* **Sparsity Without Dilution:** Preserve high-signal, low-volume Solana/quant hubs; explicitly flag broad mainstream/spam channels rather than letting raw cast volume dominate rankings.

---

## 3. Neynar V2 API Endpoints & Discovery Strategy

Base URL: `https://api.neynar.com`  
Required Header: `{"x-api-key": api_key, "accept": "application/json"}`

Implement a clean thin client module (`src/utils/neynar.py`) wrapping `get_with_backoff`, and use it inside `src/ingestion/farcaster_node_map.py`:

### Step A — Channel Search (Seed Hubs)
Query `GET /v2/farcaster/channel/search` (`limit=50`) across targeted Solana/crypto-trading queries:
* `["solana", "sol", "defi", "trading", "crypto", "memecoins", "perp", "quant", "markets", "polymarket"]`
* Deduplicate channels by `id` (`channel_id`) and capture `id`, `name`, `url` (`parent_url`), `description`, `follower_count`, `created_at`, and `lead` user metadata if present.

### Step B — Cast Search (Smart-Money Channel Discovery)
Query `GET /v2/farcaster/cast/search` (`limit=100`, up to 2–3 pages per query, `priority_mode=true` if supported—gracefully omit/fallback if rejected with HTTP 400) across targeted queries:
* `["$SOL", "solana", "SOLUSDT", "solana defi", "polymarket sol"]`
* Extract author metadata (`fid`, `username`, `follower_count`, `power_badge`, and Neynar quality score via `author.get("score") or author.get("experimental", {}).get("neynar_user_score")`) and the cast's channel (`parent_url` / `channel.id`).
* Identify **high-signal users** (`power_badge == True` OR `neynar_user_score >= 0.70`, with fallback diagnostic at `>= 0.55` recorded in the audit) and discover any additional `parent_url` / channel IDs where these users frequently post about Solana even if the channel name didn't match Step A.

### Step C — Channel Quality Sampling & Historical Depth Probe
Take the top ~20–25 candidate channels (combining exact Solana matches from Step A + top high-signal-user hubs from Step B):
1. Fetch up to **3 pages (`limit=100`, max 300 casts)** from `GET /v2/farcaster/feed/channels` (`channel_ids=<id>`, `with_recasts=false`) — or fallback to `GET /v2/farcaster/feed` (`feed_type=filter`, `filter_type=parent_url`, `parent_url=<url>`) if a hub only has a `parent_url`.
2. For each sampled channel, compute:
   * `sample_cast_count`, `unique_authors`
   * `quality_cast_count` & `quality_cast_share` (casts by authors with `power_badge == True` OR `neynar_user_score >= 0.70`)
   * `power_badge_cast_share` (casts by authors with `power_badge == True`)
   * `sol_keyword_share` (fraction of sampled casts mentioning `\b(sol|solana|\$sol|jup|raydium|drift|pump\.fun|phantom|jito)\b`, case-insensitive)
   * `oldest_sampled_ts` & `newest_sampled_ts` (UTC timestamps of the oldest/newest cast in the 300-cast sample)
   * `est_casts_per_day` & `est_quality_casts_per_day`
   * `est_pages_for_365d` (estimated API pages needed to cover `2025-12-01` → `2026-12-01`, so `TASK_08` budget is known upfront)
3. **1-Year Depth Check (Top 5 Channels Only):** On the top 5 ranked Solana/high-signal channels, check whether `channel.created_at <= 2025-12-01` and run a bounded cursor probe (capped at max 15 extra pages per channel or stopping early as soon as `timestamp <= 2025-12-01T18:00:00Z`) to verify whether Neynar pagination cleanly traverses deep historical casts or hits a cursor/retention limit. Record exact `probe_oldest_ts`, `probe_pages_used`, and `reaches_train_start` (`True`/`False`).

### Step D — Composite Hub Ranking
Rank candidate channels cleanly using an interpretable, transparent composite score (documented in code & report) that rewards:
* High `sol_keyword_share` (domain relevance — so general channels don't drown out Solana rooms)
* High `quality_cast_share` (anti-sybil / smart-money density)
* Meaningful activity (`unique_authors >= 10` and `est_quality_casts_per_day >= 1.0`, avoiding dead channels)
* Bonus / pass flag if `created_at <= 2025-12-01` (covers full Phase 1A window)

---

## 4. Deliverables
1. **`src/utils/neynar.py`**:
   * Clean REST client wrapping `src/utils/http.py` (`get_with_backoff`) with `x-api-key` auth, configurable request pacing, and safe error messages (never leaking keys).
   * Helper `extract_user_quality_score(user_dict) -> float | None` checking both top-level `score` and `experimental.neynar_user_score`.
2. **`src/ingestion/farcaster_node_map.py`**:
   * CLI entry point: `python -m src.ingestion.farcaster_node_map` (supports `--force` to re-pull raw data and `--offline` to rebuild interim CSVs and report strictly from `data/raw/farcaster_discovery_raw.json`).
   * Clean pure functions (`score_and_rank_hubs`, `extract_seed_users`, `build_audit_report`) separated from network I/O so unit tests run 100% offline.
3. **Artifacts Generated (Atomic Writes):**
   * `data/raw/farcaster_discovery_raw.json` (immutable raw Neynar payloads + `fetched_at` + query metadata)
   * `data/interim/farcaster_target_hubs.csv` (ranked candidate channels with all quality, relevance, volume, and depth-probe columns)
   * `data/interim/farcaster_seed_users.csv` (deduplicated high-signal Solana-active users discovered in Step B/C: `fid`, `username`, `power_badge`, `neynar_user_score`, `follower_count`, `sol_cast_count`, `top_channels`)
   * `reports/farcaster_discovery_audit.md` (clear markdown summary: top 15 ranked hubs table, top 15 seed smart-money users table, 1-year historical depth probe results, estimated API credit/page budget for `TASK_08`, and go/no-go assessment on Farcaster historical coverage for `2025-12-01` → `2026-12-01`).
4. **`tests/unit/test_farcaster_node_map.py`**:
   * **`@pytest.mark.synthetic` (100% offline, zero network calls):**
     * Score extraction test (handles top-level `score`, nested `experimental.neynar_user_score`, and missing score cleanly).
     * Hub scoring & ranking test (verifies a focused, high-quality Solana channel outranks a noisy high-volume spam channel).
     * Offline determinism test (running offline builder twice on a fixture payload produces identical DataFrames).
     * API key safety test (verifies missing `NEYNAR_API_KEY` raises clear `RuntimeError`, and client never includes key in repr/logs).
   * **`@pytest.mark.data` (runs on generated outputs, skips cleanly if absent):**
     * Verifies `data/raw/farcaster_discovery_raw.json`, `data/interim/farcaster_target_hubs.csv`, `data/interim/farcaster_seed_users.csv`, and `reports/farcaster_discovery_audit.md` exist and are non-empty.
     * Verifies unique `channel_id` in target hubs, unique `fid` in seed users, valid `[0, 1]` bounds on share metrics, and zero NaN in key identifier/rank columns.

---

## 5. Verification Checklist (Must Pass Before Completion)
1. Run `python -m src.ingestion.farcaster_node_map` — pulls discovery data cleanly from Neynar V2, writes raw JSON and interim CSVs + audit report.
2. Run `python -m src.ingestion.farcaster_node_map --offline` — confirms deterministic byte-identical rebuild of CSVs and report with zero network calls.
3. Run `pytest` — all 86 existing tests PLUS all new `test_farcaster_node_map.py` tests pass.
4. Run `shasum -a 256 -c data/CHECKSUMS.sha256` — confirms all 6 Phase 1A files remain `OK`.
5. Update `docs/ARCHITECTURE.md` (replacing any stale `TASK_04` reference with `TASK_07`) and `README.md` briefly.
6. Do **not** commit automatically; stop and paste the key findings from `reports/farcaster_discovery_audit.md` (top hubs, historical depth probe results, and go/no-go coverage summary) for Architect review.
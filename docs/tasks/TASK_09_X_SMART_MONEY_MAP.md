# TASK 09 — Phase 1D (Step 1): Complete X Smart-Money Follow Graph & Multi-Season Calibration Probe

## 1. Objective
Build a resilient, budget-guarded, two-stage X discovery pipeline (`src/ingestion/x_smart_money_map.py`) using TwitterAPI.io (`https://api.twitterapi.io`, header `X-API-Key: $TWITTERAPI_IO_KEY`) to:
1. Pull profile metadata and the **complete followings list** (`pageSize=200`, full cursor traversal with no arbitrary 400-account recency cutoff) across **15 verified Solana ecosystem anchor accounts**—capturing both longtime core Solana operators and newer builders without recency bias.
2. Build the full **smart-money mutual-follow graph** to mathematically isolate high-signal Solana insiders followed across multiple anchors and pillars, cleanly separating focused insiders from mainstream mega-celebrities and spam/bot accounts.
3. Run a **multi-season historical depth & density probe** across 3 chronological slices strictly inside the `train` window of `configs/benchmark_split.json` (zero hardcoded dates, zero peeking at Validation or Test) to:
   * Verify `advanced_search` cleanly retrieves historical tweets all the way back to the start of `train` (`train.eventStartTime_start`).
   * Measure true seasonal tweet volume and spam rates for both **Stream 1 (Smart-Money Insiders)** and **Stream 2 (Wide `$SOL` Crowd)** so `TASK_10` has an exact 1-year credit/USD budget.

---

## 2. Guardrails, Budget Safety & Non-Negotiable Invariants
* **Credit Ledger & Safety Brake:**
  * Track exact estimated credits on every call using TwitterAPI.io's published credit schedule (`$1.00 = 100,000 credits`):
    * `/twitter/user/info`: `18` credits/call
    * `/twitter/user/followings`: `max(15, count * rate)` where `rate = 1` if `count >= 200`, `2` if `100 <= count <= 199`, `3` if `count < 100` (minimum 60 credits if `20 <= count < 100` or 15 if empty; follow docs safely by charging `max(15, count * rate)`)
    * `/twitter/tweet/advanced_search`: `max(15, 15 * len(tweets))`
  * Enforce `--credit-budget` (default `500_000` credits = `$5.00`; expected actual run is ~`100_000–200_000` credits = `$1–$2`). Stop gracefully before issuing any call that would exceed budget.
  * **Immediate Stop on HTTP `402`:** If TwitterAPI.io returns `HTTP 402`, halt further network calls immediately, write partial results to `data/raw/x_discovery_raw.partial.json`, and exit cleanly with code `2`.
* **Paid-Tier Pacing & Resilience:**
  * Paid accounts allow `20 req/s`; use a conservative default `--min-interval-sec 0.2` (`5 req/s`, configurable via CLI) to stay well under burst ceilings.
  * HTTP `429` responses from TwitterAPI.io do not include `Retry-After`; retry on `429`, `5xx`, and transient network errors with exponential backoff starting at `2.0s` (max 5 retries). Keep the exact same cursor on retry (cursors do not expire on `429`).
* **Pagination & Schema Normalization Invariants:**
  * **Stop pagination strictly on `has_next_page is False` or empty/null `next_cursor`** (never stop early just because a page returned fewer than 200 items), paired with a high safety ceiling (`--max-following-pages 100`, i.e., up to 20,000 followings per anchor, to guard against infinite cursor loops while capturing 100% of every anchor's real follow list).
  * **Important API Schema Quirk:** `/twitter/user/info` returns **camelCase** keys (e.g., `userName`, `statusesCount`, `isBlueVerified`, `createdAt`), whereas `/twitter/user/followings` returns **snake_case** keys (e.g., `user_name`/`screen_name`, `statuses_count`, `is_blue_verified`, `followers_count`, `following_count`). Write a single defensive `normalize_user_record(raw_user)` helper that handles both camelCase and snake_case cleanly and asserts key fields are parsed.
* **Secrets Hygiene:**
  * Load `TWITTERAPI_IO_KEY` from `.env` via `python-dotenv` / `os.environ`. Never log, print, or serialize the key in any output, raw JSON, exception, or `repr`.
* **Dynamic Date Alignment (Zero Hardcoded Dates):**
  * Read exact `train`, `val`, `test`, and `chainlink` boundaries from `configs/benchmark_split.json`.
  * Derive all 3 calibration probe windows strictly inside `[train.eventStartTime_start, train.eventStartTime_end]` (zero Validation or Test peeking).
* **No Selection Leakage:** Rank candidate accounts strictly on anchor follow-graph overlap, pillar diversity, bio/domain relevance, and account hygiene—never on SOL price returns or `outcome_up`.
* **Do Not Touch Locked Artifacts:** Never modify Phase 1A `data/raw/*`, `data/CHECKSUMS.sha256`, `data/processed/*`, or `configs/benchmark_split.json`.
* **Two-Stage Immutability & Offline Determinism:**
  * Live run writes immutable raw payloads + `fetched_at` + credit ledger atomically to `data/raw/x_discovery_raw.json` (never overwrite without `--force`).
  * `--offline` rebuilds `data/interim/x_smart_money_accounts.csv` and `reports/x_discovery_audit.md` deterministically with zero network calls and without requiring `TWITTERAPI_IO_KEY`.

---

## 3. Anchor Account List (15 Verified Solana Ecosystem Anchors)
Store as `SOLANA_ANCHOR_HANDLES` grouped by pillar:
* **Core Protocol (4):** `toly`, `rajgokal`, `calilyliu`, `vibhu`
* **DeFi, Perps & MEV Builders (6):** `0xMert_`, `weremeow`, `cindyleowtt`, `buffalu__`, `armaniferrante`, `metaproph3t`
* **Solana Risk, Research & Funds (5):** `0xIchigo`, `tarunchitra`, `KyleSamani`, `Austin_Federa`, `SolanaLegend`

---

## 4. Technical Architecture & Deliverables

### A. TwitterAPI.io Thin Client (`src/utils/twitterapi.py`)
* Base URL: `https://api.twitterapi.io`, header `{"X-API-Key": api_key, "Accept": "application/json"}`.
* Proactive rate limiter (`min_interval_sec=0.2`), exponential backoff on `429`/`5xx`/network errors, immediate `InsufficientCreditsError` on `HTTP 402`, live cumulative `credits_used` & `requests_made` tracker with pre-call `credit_budget` guard.
* Clean endpoint wrappers:
  * `get_user_info(username) -> dict` (`GET /twitter/user/info?userName=<username>`)
  * `get_user_followings_page(username, cursor=None, page_size=200) -> dict` (`GET /twitter/user/followings?userName=<username>&pageSize=200[&cursor=...]`)
  * `advanced_search_page(query, query_type="Latest", cursor=None) -> dict` (`GET /twitter/tweet/advanced_search?query=<q>&queryType=Latest[&cursor=...]`)
* Defensive `normalize_user_record(raw_user) -> dict` normalizing both camelCase and snake_case TwitterAPI.io user payloads into one canonical schema (`id`, `username`, `name`, `description`, `followers`, `following`, `statuses_count`, `is_blue_verified`, `created_at`).

### B. Discovery & Multi-Season Probe Pipeline (`src/ingestion/x_smart_money_map.py`)
CLI entry point: `python -m src.ingestion.x_smart_money_map`
Flags:
* `--offline`: Rebuild CSVs and audit report strictly from `data/raw/x_discovery_raw.json`.
* `--force`: Allow overwriting an existing `data/raw/x_discovery_raw.json`.
* `--max-following-pages`: Default `100` (full traversal up to 20,000 followings per anchor).
* `--credit-budget`: Default `500000` (`$5.00` hard cap).
* `--min-interval-sec`: Default `0.2`.

#### Stage 1 — Live Collection (Written Atomically to `data/raw/x_discovery_raw.json`)
1. **Step 1 — Anchor Verification (15 calls, ~270 credits):**
   * Fetch `get_user_info` for all 15 anchors, normalize, and log any missing/suspended handles cleanly.
2. **Step 2 — Complete Anchor Follow-Graph Traversal (~40k–55k followings, ~$0.45–$0.60):**
   * For each verified anchor, paginate `/twitter/user/followings` (`pageSize=200`) until `has_next_page is False` / empty cursor (or safety cap `--max-following-pages`).
   * Deduplicate user IDs per anchor cleanly and save compact normalized profiles + `anchor_handle` into raw JSON.
3. **Step 3 — Multi-Season Historical Depth & Volume Probe (~$0.50–$1.20):**
   * Dynamically construct **3 separate UTC probe slices strictly inside `train`** from `configs/benchmark_split.json`:
     * **Slice 1 (Train Start — Depth Verification):** `[train_start, train_start + 48h]` — explicitly proves `advanced_search` reaches all the way back to the first hour of the locked dataset!
     * **Slice 2 (Mid-Train):** 48-hour window centered at the midpoint of `train`.
     * **Slice 3 (Late-Train):** `[train_end - 48h, train_end]`.
   * Using the in-memory ranked mutual-follow list from Step 2, take the **top 30 highest-ranked non-mega smart-money candidates** (split cleanly into 2 batched `from:` queries of 15 handles each so every query stays well under length limits):
     * Query format: `(from:h1 OR from:h2 OR ... OR from:h15) -is:retweet lang:en since_time:<t0> until_time:<t1>`
     * Paginate each slice up to `max_pages=10` (up to 200 tweets/batch/slice) so we measure the **true uncensored tweet rate** (and flag if any slice hit the page cap).
   * Run **Wide Crowd `$SOL` probe queries** on a 1-hour slice inside each of the 3 seasonal windows (`max_pages=5` = up to 100 tweets per 1h slice):
     * `("$SOL" OR "Solana") -is:retweet -airdrop -giveaway -presale lang:en since_time:<t0> until_time:<t0+3600>`
   * Save all probe tweets, exact query strings, slice timestamps, and page-cap flags into raw JSON.

#### Stage 2 — Offline Ranking, Filtering & Cost Modeling (Pure Functions)
Separate all scoring and reporting logic from network I/O (`score_and_rank_accounts`, `estimate_task10_budget`, `build_x_discovery_audit`):
* **Overlap & Graph Metrics per Candidate Account:**
  * `anchor_overlap_count` (out of 15), `anchor_overlap_share` (`anchor_overlap_count / n_valid_anchors`)
  * `pillar_overlap_count` (out of 3 pillars: Core / DeFi-MEV / Research-Funds)
  * `anchors_following` (comma-separated list), `pillars_following`
  * `is_seed_anchor` (boolean — anchors themselves are included and clearly flagged)
  * `selectivity_ratio`: `anchor_overlap_count / log10(max(followers, 100))` — directly rewards **high insider consensus per unit of mainstream fame** (surfacing true hidden smart money!)
* **Account Hygiene & Tier Classification:**
  * `flag_mega_account`: `followers > 500_000` (kept visible in CSV for transparency, but separated from focused insiders so Elon/Donald/Vitalik never displace real Solana operators)
  * `flag_low_activity`: `statuses_count < 100`
  * `flag_spam_bio`: regex check for giveaway/promo/shill bios (`giveaway`, `dm for promo`, `100x calls`, `paid promo`)
  * `bio_solana_crypto_match`: regex matching Solana/DeFi/MEV/trading/quant/perps/crypto terms in `description` or `name`
  * `smart_money_tier`:
    * **`tier_1_core_insider`**: `anchor_overlap_count >= 5`, `pillar_overlap_count >= 2`, not mega/spam/low-activity
    * **`tier_2_strong_insider`**: `anchor_overlap_count >= 3`, not mega/spam/low-activity
    * **`tier_3_watch`** / **`excluded_mega_or_noise`**
* **Composite Smart-Money Score:**
  * Transparent formula combining `anchor_overlap_count`, `pillar_overlap_count`, `selectivity_ratio`, and `bio_solana_crypto_match`, cleanly downweighting `flag_mega_account` and excluding `flag_spam_bio`/`flag_low_activity` from top ranks.
* **Exact 1-Year `TASK_10` Budget Table:**
  * Read exact locked financial span (`train.eventStartTime_start - 48h` warm-up buffer through `test.eventStartTime_end` for Binance regime, AND through `chainlink.eventStartTime_end` for full span) directly from `configs/benchmark_split.json`.
  * Using the empirical 3-season probe rates (min / mean / max across Winter, Spring, Late-Train), output a clear **1-Year Budget & Coverage Table** in `reports/x_discovery_audit.md` projecting tweet count, tweets/hour, credits, and USD cost (`$1 = 100,000 credits`) for:
    * Top 100, Top 150, and Top 250 Smart-Money accounts (plus all `tier_1_core_insider` accounts)
    * Optional Wide Crowd hourly stratified stream (e.g., 20 tweets/hour across the locked window)

### C. Artifacts Generated (Atomic Writes)
1. `data/raw/x_discovery_raw.json` (git-ignored raw pull + exact credit ledger)
2. `data/interim/x_smart_money_accounts.csv` (complete ranked insider directory with overlap counts, pillar diversity, selectivity ratio, tier, flags, and score)
3. `reports/x_discovery_audit.md`:
   * Credit & request summary (actual credits & USD spent vs. budget; stop reason if any).
   * Anchor table (15 anchors, verified status, reported `following` count vs. actual followings fetched — verifying 100% full traversal).
   * Overlap distribution (`>= 2`, `>= 3`, `>= 4`, `>= 5`, `>= 7`, `>= 10` anchors) & tier counts.
   * **Top 40 Discovered Smart-Money Insiders** (handle, name, followers, overlap count, pillar count, tier, bio snippet, score).
   * **3-Season Historical Depth & Volume Probe Table** (exact min/max tweet timestamps for Slice 1/2/3 proving `train_start` coverage, tweets/account/day, Wide Crowd hourly rate, spam check).
   * **Exact Projected 1-Year `TASK_10` Budget Table** + Go/No-Go verdict.

### D. Unit Tests (`tests/unit/test_x_smart_money_map.py`)
* **`@pytest.mark.synthetic` (100% offline, zero network calls):**
  * Schema normalization test: verifies `normalize_user_record` parses both camelCase (`/twitter/user/info`) and snake_case (`/twitter/user/followings`) payloads identically.
  * Credit calculation & budget brake test: verifies tiered credit math, budget cap halt, and immediate `InsufficientCreditsError` on HTTP `402`.
  * Pagination invariant test: verifies loop continues past a short page when `has_next_page=True`, stops cleanly when `has_next_page=False` or `next_cursor` is empty/null, and respects `max_pages`.
  * Mutual-follow & selectivity ranking test: verifies a focused Solana builder (15k followers, followed by 6 anchors across 3 pillars) outranks a mega-celebrity (50M followers, followed by 6 anchors) and spam accounts.
  * Dynamic date alignment test: verifies all 3 seasonal probe slices derive strictly from `configs/benchmark_split.json` inside `train` with zero Validation/Test overlap.
  * Offline determinism & secret-safety tests: two offline rebuilds yield byte-identical CSVs and report; missing `TWITTERAPI_IO_KEY` raises `RuntimeError` and key never appears in logs/repr/outputs.
* **`@pytest.mark.data` (runs on generated outputs, skips cleanly if absent):**
  * Verifies `data/raw/x_discovery_raw.json`, `data/interim/x_smart_money_accounts.csv`, and `reports/x_discovery_audit.md` exist and are non-empty.
  * Verifies unique `user_id`/`username`, valid overlap counts (`<= 15`), and zero leakage of `TWITTERAPI_IO_KEY` in any generated file.

---

## 5. Verification Checklist (Must Pass Before Completion)
1. Run `python -m src.ingestion.x_smart_money_map` — pulls full followings for all 15 anchors + 3-season probe within the `$5.00` safety budget, writes raw JSON, interim CSV, and audit report.
2. Run `python -m src.ingestion.x_smart_money_map --offline` — confirms byte-identical deterministic rebuild with zero network calls.
3. Run `pytest` — all 86 existing tests PLUS all new `test_x_smart_money_map.py` tests pass.
4. Run `shasum -a 256 -c data/CHECKSUMS.sha256` — confirms all 6 Phase 1A files remain `OK`.
5. Update `docs/ARCHITECTURE.md` and `README.md` briefly to document `TASK_09`.
6. Do **not** commit automatically; paste the credit/USD summary, anchor coverage, overlap tier counts, top discovered insiders, and the 1-year `TASK_10` budget table from `reports/x_discovery_audit.md` for Architect review.
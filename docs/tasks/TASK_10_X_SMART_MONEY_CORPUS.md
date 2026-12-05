# TASK 10 — Phase 1D (Step 2): Resumable 1-Year X Smart-Money Corpus Ingestion (150 Accounts)

> **Amendment (Architect-approved, after the Week-1 smoke test):** `has_next_page == False` and empty replies are not
> reliable end-of-data signals in `advanced_search` (5 of 10 shards were silently incomplete). The Stage 1 stop rule
> is replaced by watermark-restart recovery (Section 4A).

## 1. Objective
Build a resilient, shard-resumable, two-stage historical tweet ingestion pipeline (`src/ingestion/x_smart_money_corpus.py`) using `src/utils/twitterapi.py` to pull the full 1-year tweet history (including replies, excluding retweets) for our locked **150-account Solana Smart-Money cohort** dynamically aligned to `configs/benchmark_split.json`.

Output a clean, deduplicated, leak-free corpus at `data/processed/x_smart_money_tweets.csv` and a coverage/quality audit at `reports/x_corpus_audit.md` ready for `TASK_11` (Phase 2B psycholinguistic feature engineering).

---

## 2. Guardrails, Budget Safety & Non-Negotiable Invariants
* **Do Not Touch Locked Artifacts:** Never modify Phase 1A `data/raw/*`, `data/CHECKSUMS.sha256`, `data/processed/sol_*`, `data/processed/control_test_predictions.csv`, `data/raw/x_discovery_raw.json`, or `configs/benchmark_split.json`.
* **Dynamic Date Alignment (Zero Hardcoded Dates):**
  * Read exact split timestamps strictly from `configs/benchmark_split.json`.
  * Define corpus window:
    * `window_start = train.eventStartTime_start - 48 hours` (48h pre-window warm-up buffer so Phase 2 rolling EWMA features have full signal on hour 1 of `train`).
    * `window_end = chainlink.eventStartTime_end` (covers Train, Val, Test, and the Chainlink diagnostic cleanly).
* **Anti-Survivorship Account Creation Filter:**
  * Every account in the 150-account cohort must have a valid `created_at <= train.eventStartTime_start`. Log the exact count of candidate accounts excluded by this filter in `reports/x_corpus_audit.md`.
* **Resumable Sharded Persistence (Never Re-Pay for Completed Work):**
  * Partition the download into deterministic `(batch_id, chunk_id)` shards saved individually in `data/raw/x_smart_money_shards/batch_{batch_id:02d}_chunk_{chunk_id:03d}.json` via atomic temp-file replace.
  * Each shard file is written **only after** its pagination finishes cleanly (including `status: "complete"`, `query`, `since_time`, `until_time`, `pages_fetched`, `hit_page_cap`, `restarts_used`, `tweets_recovered_via_restart`, `hit_restart_cap`, `credits_used`, `fetched_at`, and `tweets`). A shard lacking the restart fields is refused, never resumed over.
  * **Default Behavior = Resume:** On every run, skip any shard file that already exists and has `status == "complete"`. Never overwrite existing completed shards without explicit `--force`.
  * Maintain an atomically updated progress ledger at `data/raw/x_smart_money_manifest.json` tracking completed shards, remaining shards, total raw tweets, and cumulative estimated credits/USD.
* **Hard Credit Budget & Graceful Stop:**
  * Default `--credit-budget 4500000` (`$45.00` hard cap — covers the `$31` mean and `$37.70` upper estimate with buffer while capping runaway spend).
  * On `HTTP 402` (`InsufficientCreditsError`), credit budget exhaustion, or `KeyboardInterrupt` (`Ctrl-C`), **preserve all completed shards on disk**, update `x_smart_money_manifest.json`, and exit cleanly (code `2` for `402`, code `3` for budget cap, code `130` for interrupt) so re-running resumes from the exact next unfinished shard with zero wasted spend.
* **Paid-Tier Pacing & Query Length Safety:**
  * Default `--min-interval-sec 0.15` (~6.5 req/s, well under TwitterAPI.io's 20 req/s paid limit) with exponential backoff on `429`/`5xx`/network errors via `src/utils/twitterapi.py`.
  * **512-Character Query Cap:** Pack handles greedily into batches of **up to 15 handles** while asserting every rendered search query string is strictly `<= 512` characters (split into an extra batch automatically if long handles ever approach 512 chars).
* **Secrets & Determinism:**
  * Never log, print, or serialize `TWITTERAPI_IO_KEY`.
  * `--offline` mode must rebuild `data/interim/x_smart_money_cohort_150.csv`, `data/processed/x_smart_money_tweets.csv`, and `reports/x_corpus_audit.md` deterministically (byte-identical across reruns) with zero network calls and no API key required.

---

## 3. Cohort Selection Specification (`select_smart_money_cohort`)
Build a deterministic **150-account cohort** saved to `data/interim/x_smart_money_cohort_150.csv`:
1. **15 Seed Anchors (Always Included):**
   * Take the 14 verified anchors from `data/raw/x_discovery_raw.json` PLUS `mert` (replacing the missing `0xMert_`, looked up from `data/interim/x_smart_money_accounts.csv`).
   * Keep all 15 anchors regardless of `flag_mega_account` (so `toly`, `rajgokal`, `mert`, and `weremeow` are included!).
   * Verify each anchor's `created_at <= train.eventStartTime_start` (log transparently if any anchor lacks `created_at`, do not silently drop an anchor).
2. **Top 135 Discovered Insiders:**
   * Read `data/interim/x_smart_money_accounts.csv` ordered by descending composite `score` (deterministic tie-break on `anchor_overlap_count` desc, `username` asc).
   * Exclude accounts already in the 15 anchors (case-insensitive username + `user_id` dedup).
   * Exclude `flag_mega_account == True` (`followers > 500_000`), `flag_spam_bio == True`, `flag_low_activity == True`.
   * Exclude accounts whose `created_at` is missing or `> train.eventStartTime_start`.
   * Take the top **135** remaining accounts (total cohort = **150**).
3. **Cohort CSV Columns:**
   * `cohort_rank` (`1..150`), `batch_id` (`0..N-1`), `user_id`, `username` (canonical lowercase), `name`, `is_seed_anchor`, `anchor_overlap_count`, `pillar_overlap_count`, `followers`, `created_at`, `score`.

---

## 4. Technical Architecture & Deliverables

### A. Ingestion & Corpus Builder (`src/ingestion/x_smart_money_corpus.py`)
CLI entry point: `python -m src.ingestion.x_smart_money_corpus`
Flags:
* `--dry-run`: Build `data/interim/x_smart_money_cohort_150.csv`, compute the exact batch & weekly shard plan, assert every query is `<= 512` chars, print estimated shard count + credits/USD + cohort summary, and exit cleanly with **zero network calls**.
* `--offline`: Skip all network calls; rebuild `data/processed/x_smart_money_tweets.csv` and `reports/x_corpus_audit.md` strictly from completed shards in `data/raw/x_smart_money_shards/`.
* `--force`: Ignore completed shards and re-pull (must NOT be default).
* `--credit-budget`: Default `4500000` (`$45.00`).
* `--min-interval-sec`: Default `0.15`.
* `--chunk-days`: Default `7` (7-day UTC time windows across `[window_start, window_end]`).
* `--max-pages-per-shard`: Default `150` pages across all cursor runs of a shard (flag `hit_page_cap=True` if ever triggered).
* `--max-restarts`: Default `25` per shard (flag `hit_restart_cap=True` if ever triggered).

#### Stage 1 — Sharded Historical Pull (`data/raw/x_smart_money_shards/`)
* For each weekly UTC chunk `[t0, t1]` across `[window_start, window_end]` and each handle batch `batch_id`:
  * Query: `(from:h1 OR from:h2 OR ...) -is:retweet lang:en since_time:<int(t0)> until_time:<int(t1)>` (`queryType=Latest`).
  * **Cursor run:** paginate with `has_next_page` / opaque `next_cursor`; a run ends on `has_next_page is False`, an empty cursor, a repeated cursor, or the page cap.
  * **Watermark-restart recovery (the end of a run, including an empty one, is not trusted):** pause ~2s and start a fresh search from the same `since_time` with `until_time = oldest_saved_ts + 1` (1-second overlap so same-second tweets are not lost; `until_time` unchanged while 0 tweets are saved), deduplicating strictly on `tweet_id`.
  * **Stop** only after **2 consecutive restarts yield zero new `tweet_id`s**, or on a safety cap (`max_restarts = 25`, or the page cap), which is flagged. Known limit: if a single second ever held more tweets than one run returns, restarts could not step past it.
  * Store compact raw tweet dicts per shard (`id`, `createdAt`, `text`, `author.id`, `author.userName`, `isReply`, `isRetweet`, `quoted_tweet` presence, `likeCount`, `replyCount`, `retweetCount`, `viewCount`, `lang`) so raw shard storage stays fast and compact while retaining all needed fields.
  * Print a clean progress line every 10 shards (shards done / total, tweets collected, cumulative estimated USD).

#### Stage 2 — Deterministic Offline Cleaning & Audit (`--offline`)
Separate pure functions (`select_smart_money_cohort`, `build_shard_plan`, `compile_clean_corpus`, `build_corpus_audit_report`) from network I/O:
1. Load all `status == "complete"` shards from `data/raw/x_smart_money_shards/`.
2. Parse timestamps to UTC ISO-8601 (`created_at`).
3. **Strict Cleaning & Hygiene:**
   * Deduplicate by `tweet_id` (deterministic ordering).
   * Drop retweets (`is_retweet == True` or text starting with `"RT @"`).
   * Drop tweets outside `[window_start, window_end]` (zero future timestamps beyond `window_end`).
   * Drop tweets whose author is not in the 150-account cohort (case-insensitive check).
   * Strip leading/trailing whitespace; drop empty-text rows.
   * Keep **both** original posts and replies, tagging `is_reply` (`bool`) and `is_quote` (`bool`) so Phase 2 can test both "all tweets" and "original-only" offline for free.
4. **Output Schema (`data/processed/x_smart_money_tweets.csv`):**
   * Sorted strictly ascending by `(created_at, tweet_id)`:
   * `tweet_id`, `created_at`, `author_username`, `author_id`, `is_seed_anchor`, `cohort_rank`, `is_reply`, `is_quote`, `like_count`, `reply_count`, `retweet_count`, `view_count`, `text`.
   * Assert unique `tweet_id`, zero nulls in key columns (`tweet_id`, `created_at`, `author_username`, `text`), and `min(created_at) >= window_start` & `max(created_at) <= window_end`.
5. **Coverage & Quality Audit (`reports/x_corpus_audit.md`):**
   * Pull status (completed shards / total shards, any `hit_page_cap` or `hit_restart_cap` shards, total restarts and tweets recovered via restart, cumulative credits & estimated USD).
   * Cohort summary (15 anchors + 135 insiders, count of accounts excluded by `created_at > train_start` filter, batch count, max query length).
   * **Per-Split Coverage Table** (`warmup`, `train`, `val`, `test`, `chainlink`): total tweets, mean tweets/hour, % of hours with `>= 1` tweet, % of 12h rolling windows with `>= 10` tweets, max consecutive empty-hour gap.
   * **Reply vs. Original Breakdown:** share of replies, original-only tweets/hour vs. all tweets/hour.
   * **Author Concentration Table (Top 15 Most Prolific Accounts):** tweet count and % share of corpus (explicitly flagging if any single account exceeds 10% of the entire corpus!).
   * Go/No-Go readiness verdict for `TASK_11` (Phase 2B Psycholinguistic Feature Engineering).

### B. Unit Tests (`tests/unit/test_x_smart_money_corpus.py`)
* **`@pytest.mark.synthetic` (100% offline, zero network calls):**
  * Cohort selection test: verifies all 15 anchors (including `mert` and mega-anchors like `toly`) are kept, non-anchor megas/spam are excluded, accounts with `created_at > train_start` are excluded, and total count == 150 (or exact synthetic target).
  * Query packing & 512-char invariant test: verifies every generated query is strictly `<= 512` characters even with long 15-char usernames.
  * Dynamic window & chunking test: verifies `[train_start - 48h, chainlink_end]` is read strictly from `benchmark_split.json` with contiguous non-overlapping UTC chunks.
  * Resumability & interrupt safety test: simulates a failure / `HTTP 402` midway through shards, verifies completed shards stay intact on disk, and confirms a resumed run makes **zero** API calls for already-completed shards.
  * Offline cleaning & determinism test: verifies `tweet_id` deduplication, retweet removal, out-of-window dropping, reply tagging, and byte-identical CSV + report across two runs.
  * Watermark-restart tests: (a) premature `has_next_page == False` recovered by restart; (b) transient empty first reply (Batch 00 case) recovered; (c) same-second tweets preserved without looping; restart cap flagged.
* **`@pytest.mark.data` (runs on generated corpus, skips cleanly if `x_smart_money_tweets.csv` does not yet exist):**
  * Verifies `data/interim/x_smart_money_cohort_150.csv` has exactly 150 unique accounts (15 anchors + 135 insiders).
  * Verifies `data/processed/x_smart_money_tweets.csv` has unique `tweet_id`, zero retweets, strictly ascending `created_at` within `[window_start, window_end]`, and zero leakage of `TWITTERAPI_IO_KEY`.

---

## 5. Two-Stage Execution & Verification Checklist
1. **Stage A (Claude Code implements & STOPS before live paid pull):**
   * Implement `src/ingestion/x_smart_money_corpus.py`, `tests/unit/test_x_smart_money_corpus.py`, and update `docs/ARCHITECTURE.md` + `README.md`.
   * Run `pytest` — all 121 existing tests PLUS all new synthetic `test_x_smart_money_corpus.py` tests pass (new data tests skip cleanly until the live pull runs).
   * Run `python -m src.ingestion.x_smart_money_corpus --dry-run` (zero network calls, $0 spent).
   * Run `shasum -a 256 -c data/CHECKSUMS.sha256` — all 6 Phase 1A files remain `OK`.
   * **STOP and report the `--dry-run` summary** (exact 150-account cohort confirmation, excluded post-start accounts count, batch count, shard count, max query length, and exact time window) so the user can confirm their TwitterAPI.io balance before launching the live pull.
2. **Stage B (After user approves live pull):**
   * Run `python -m src.ingestion.x_smart_money_corpus` (resumable pull into `data/raw/x_smart_money_shards/`).
   * Run `python -m src.ingestion.x_smart_money_corpus --offline` (verifies byte-identical deterministic rebuild).
   * Run full `pytest` (all synthetic + data tests pass) and paste key findings from `reports/x_corpus_audit.md` for Architect review.
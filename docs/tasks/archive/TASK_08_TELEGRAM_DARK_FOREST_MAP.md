# TASK 08 — Phase 1C (Step 1): Telegram "Dark Forest" Graph Traversal & Hub Discovery (+ Farcaster Deprecation)

## 1. Objective
1. **Archive Farcaster (Housekeeping):** Officially mark Phase 1B (Farcaster) as **Audited & Rejected** in `docs/ARCHITECTURE.md` (documenting our empirical `TASK_07` audit findings: <1 quality cast/day in dedicated Solana rooms, single-author dominance in `#solana`, and Ethereum/Base skew). Keep existing `TASK_07` code and tests untouched so the 95-test suite remains green.
2. **Build Safe Telegram Dark Forest Discovery (`src/ingestion/telegram_node_map.py`):** Using Telethon (MTProto) strictly in **read-only mode**, execute our locked 2-layer traversal starting from 3 vetted Solana seed groups (`@helius_help`, `@raydiumprotocol`, `@Pyth_Network`):
   * **Layer A (Active-Author Overlap):** Pull bounded recent message history across the 3 seed groups and cross-reference active non-bot `sender_id`s to isolate high-signal operators active across **≥ 2** seed groups.
   * **Layer B (Hidden Channel Discovery via Citations + Recommendations):** Extract forwarded channel sources (`fwd_from`) and `t.me/` links shared by overlapping authors (tracked separately from general room mentions to prevent dilution), cross-checked with Telegram's native subscriber-overlap API (`channels.getChannelRecommendations`), to rank adjacent hidden/high-signal Solana channels.
   * **Historical Depth Probe:** For each top candidate channel (without joining), check the oldest available message timestamp in a single lightweight RPC call (`iter_messages(..., limit=1, reverse=True)`) to verify coverage against our locked Phase 1A window (`2025-12-01T18:00:00Z` → `2026-12-01T17:00:00Z`).
   * Export ranked target channels to `data/interim/telegram_target_hubs.csv` and a decision audit to `reports/telegram_discovery_audit.md` before scraping any full 1-year corpus in `TASK_09`.

---

## 2. Account Safety, Secrets & Non-Negotiable Invariants
* **Personal Account Protection (STRICT READ-ONLY):**
  * **Never** send messages, DM users, join/leave chats, or scrape member lists (`get_participants`). Only read messages from the 3 already-joined seed groups and read-only metadata/samples from public channels.
  * **Gentle Pacing:** Add jittered async sleep (`1.5s–2.5s`) between entity lookups, recommendation calls, and candidate channel probes, plus small pauses (`0.5s–1.0s`) between history pagination chunks. Cap total candidate probes at **25 channels max**.
  * **Strict `FloodWaitError` Handling:** Catch `telethon.errors.FloodWaitError` everywhere. If `e.seconds <= 120`, log and `await asyncio.sleep(e.seconds + 2)` then retry once. If `e.seconds > 120` (or on `UserBannedInChannelError` / `AuthKeyError` / `RPCError` restriction), **stop immediately and cleanly**—never crash-loop or hammer the API.
* **Session & Secrets Hygiene:**
  * Load `TELEGRAM_API_ID` (int) and `TELEGRAM_API_HASH` (str) from `.env`. Never print, log, or write `api_id`, `api_hash`, phone numbers, or session strings into any file or report.
  * Store the Telethon SQLite session file in `.sessions/telegram_research.session` (chmod `0700` on `.sessions/`, `0600` on session file).
  * **Update `.gitignore` immediately** to ignore `.sessions/`, `*.session`, and `*.session-journal` before running any Telegram code.
  * Never read or serialize private personal DMs or unrelated user dialogs—only interact with the explicit seed handles and discovered public crypto/Solana channel entities.
* **Do Not Touch Locked Artifacts:** Never modify `data/raw/polymarket_*`, `data/raw/binance_*`, `data/CHECKSUMS.sha256`, `data/processed/*`, or `configs/benchmark_split.json`.
* **Two-Stage Immutability & Offline Determinism:**
  * Live pull saves raw sanitized discovery payloads to `data/raw/telegram_discovery_raw.json` (with `fetched_at` UTC timestamp; never overwrite without `--force`; atomic temp-file write).
  * `--offline` mode rebuilds `data/interim/telegram_overlap_authors.csv`, `data/interim/telegram_target_hubs.csv`, and `reports/telegram_discovery_audit.md` deterministically with **zero network calls** and without requiring a live Telegram session.
* **No Selection Leakage:** Rank channels strictly on author overlap, domain relevance, author diversity, and historical depth—never on SOL price or `outcome_up`.

---

## 3. Dependencies
* Install and pin `telethon` in `requirements.txt` (verify clean import on Python 3.13).

---

## 4. Technical Architecture & Deliverables

### A. Telethon Wrapper (`src/utils/telegram.py`)
* Loads `TELEGRAM_API_ID` and `TELEGRAM_API_HASH` safely from `.env` (raises clear `RuntimeError` if missing; never exposes credentials in `repr`/logs).
* Manages `.sessions/telegram_research.session` with `0700`/`0600` permissions.
* Provides `safe_tg_call(coro_fn, max_flood_wait=120)` wrapper handling `FloodWaitError` and transient network errors cleanly, plus a `jitter_sleep(min_s, max_s)` helper.
* Supports `--auth-only` interactive login flow (prompts for phone/code/2FA in user's terminal, verifies `client.is_user_authorized()`, prints logged-in confirmation without printing phone number, disconnects cleanly).
* In non-interactive discovery mode, if the session is not yet authorized, fail immediately with a clear message telling the user to run `python -m src.ingestion.telegram_node_map --auth-only` in their terminal first.

### B. Dark Forest Discovery Script (`src/ingestion/telegram_node_map.py`)
CLI entry point: `python -m src.ingestion.telegram_node_map`
Flags:
* `--auth-only`: Authenticate and save local session, then exit.
* `--offline`: Rebuild interim CSVs and audit report strictly from `data/raw/telegram_discovery_raw.json`.
* `--force`: Allow overwriting an existing `data/raw/telegram_discovery_raw.json`.
* `--max-msgs-per-seed`: Default `3000` (or capped at `90` days lookback, whichever comes first, to keep the pull fast and safe).

#### Stage 1 — Live Read-Only Collection (to `data/raw/telegram_discovery_raw.json`)
1. **Seed Groups (Default):** `["helius_help", "raydiumprotocol", "Pyth_Network"]`
2. **Layer A Pull (Recent Seed History):**
   * For each seed group, resolve via `get_input_entity`, fetch up to `--max-msgs-per-seed` recent messages (stopping early if `msg.date < fetched_at - 90 days`).
   * For each regular message (skip service messages, bots where `sender.bot == True`, deleted users, and anonymous channel posts without a user `sender_id`), record compact sanitized metadata:
     * `msg_id`, `date` (UTC ISO), `sender_id` (int), `sender_is_bot`, `text` (truncated to e.g. 600 chars for raw discovery storage), `fwd_channel_id` (if `fwd_from.from_id` is `PeerChannel`), `tme_links` (regex-extracted public `t.me/<handle>` handles, filtering out `t.me/c/`, `t.me/+`, `t.me/joinchat`, and obvious `*bot` handles).
   * Identify **Layer A overlapping authors**: non-bot `sender_id`s appearing in **≥ 2** distinct seed groups (also guard against spam accounts posting identical duplicate text across groups).
3. **Layer B Pull (Candidate Channel Discovery):**
   * **B1 — Citations from Overlapping Authors (Primary Signal):** Collect all `fwd_channel_id`s and `t.me/<handle>` targets referenced by Layer A overlapping authors.
   * **B2 — Citations from General Seed Authors (Secondary / Diagnostic Signal):** Separately count `fwd_channel_id`s and `t.me/<handle>` targets referenced by non-overlapping seed members (tagged separately so they never drown out overlap-author citations, but provide a clean fallback if overlap citations are sparse).
   * **B3 — Telegram Native Recommendations:** Call `telethon.tl.functions.channels.GetChannelRecommendationsRequest(channel=input_channel)` on each of the 3 seed groups (gracefully catching `RPCError` if a supergroup returns empty/unsupported). Record all returned recommended channels (`id`, `username`, `title`, `participants_count`, `broadcast`, `megagroup`).
4. **Candidate Probing (Read-Only, Capped at Top 25 Unique Candidates):**
   * Deduplicate candidate handles/IDs across B1 (highest priority), B3 (subscriber overlap), and B2 (top recurring citations), excluding the 3 seed groups themselves and bots/private users.
   * For each candidate (up to 25, with `1.5s–2.5s` jittered sleep):
     * Resolve read-only entity (skip cleanly on `UsernameInvalidError`, `UsernameNotOccupiedError`, `ChannelPrivateError`, or non-channel/non-group user entities).
     * Fetch up to **50 newest messages** (to measure Solana relevance, posting cadence, author diversity, and spam signals) AND **1 oldest message** via `iter_messages(entity, limit=1, reverse=True)` (1 lightweight call to check true historical depth).
     * Record `entity_id`, `username`, `title`, `entity_type` (`broadcast_channel` | `discussion_group`), `participants_count`, `sample_msg_count`, `unique_sample_authors`, `sample_messages` (compact timestamps + sender_id + truncated text), `oldest_msg_ts`, `newest_msg_ts`.

#### Stage 2 — Offline Scoring, Ranking & Audit (`--offline` pure functions)
Implement pure functions separated from Telethon I/O (`identify_overlap_authors`, `extract_tme_handles`, `score_and_rank_telegram_hubs`, `build_telegram_audit_report`):
* **Solana Relevance Regex:** `\b(sol|solana|\$sol|jup|jupiter|raydium|drift|kamino|jito|helius|pyth|meteora|orca|phantom|birdeye|marinade|bonk|pump\.fun)\b` (case-insensitive).
* **Anti-Spam / Anti-Dilution Heuristics:**
  * Flag likely pump/shill/bot rooms (e.g., high share of `"100x"`, `"airdrop"`, `"presale"`, `"dm for promo"`, `"guaranteed"`, or duplicate promotional messages).
  * Reward **overlap-author citation density** (`overlap_author_citations`, `unique_citing_overlap_authors`) and **cross-seed recommendation count** (`seed_rec_count`).
  * Gate/penalize rooms with near-zero Solana relevance (`sol_keyword_share < 0.10`) so generic crypto/Ethereum rooms cannot hijack the top ranks (lesson learned from `TASK_07`).
  * Compute `est_msgs_per_day`, `reaches_train_start` (`oldest_msg_ts <= 2025-12-01T18:00:00Z`), and `est_msgs_for_365d` (capped estimate for `TASK_09` planning).
  * Also report **seed group diagnostics** (do the 3 seed groups themselves reach `2025-12-01T18:00:00Z`, and how many overlapping authors exist across them?).

### C. Artifacts Generated (Atomic Writes)
1. `data/raw/telegram_discovery_raw.json` (immutable raw payload, git-ignored)
2. `data/interim/telegram_overlap_authors.csv` (`sender_id`, `seed_count`, `seeds_active_in`, `total_msgs`, `fwd_count`, `tme_link_count`)
3. `data/interim/telegram_target_hubs.csv` (ranked candidate channels/groups with all overlap, recommendation, relevance, spam-flag, cadence, and 1-year historical depth metrics)
4. `reports/telegram_discovery_audit.md`:
   * Seed group summary (messages pulled, date span, unique non-bot authors, pairwise & 3-way author overlap matrix).
   * Top 15 ranked Dark Forest candidate hubs table (clearly separating `broadcast_channel` vs `discussion_group`, overlap citations, rec count, Solana share, daily cadence, `oldest_msg_ts`, `reaches_train_start`, spam flags).
   * Go/No-Go assessment & recommended channel subset + message budget for `TASK_09` (full 1-year historical pull).

### D. Unit Tests (`tests/unit/test_telegram_node_map.py`)
* **`@pytest.mark.synthetic` (100% offline, zero Telegram calls):**
  * Layer A overlap test: verifies multi-seed non-bot authors are captured, single-seed users and bots are excluded, and duplicate-text spam across seeds is flagged.
  * `extract_tme_handles` test: extracts clean public `t.me/<handle>` links, ignores `t.me/c/...`, `t.me/+...`, bots, and seed self-links.
  * Layer B scoring & ranking test: verifies an overlap-cited, Solana-relevant, 1-year-deep room outranks a high-volume generic/shill room.
  * Offline determinism test: running the Stage 2 builder twice on a synthetic raw fixture yields byte-identical CSVs and report.
  * Credential safety test: verifies missing `TELEGRAM_API_ID`/`TELEGRAM_API_HASH` raises clean `RuntimeError` and credentials never appear in string representations.
* **`@pytest.mark.data` (runs on generated files, skips cleanly if absent):**
  * Verifies `data/raw/telegram_discovery_raw.json`, `data/interim/telegram_overlap_authors.csv`, `data/interim/telegram_target_hubs.csv`, and `reports/telegram_discovery_audit.md` exist and are non-empty.
  * Verifies unique candidate IDs, valid `[0, 1]` share bounds, and confirms `TELEGRAM_API_HASH` does not appear anywhere in `telegram_discovery_raw.json` or the report.

---

## 5. Execution & Verification Checklist
1. **Claude Code implements first (STOP before live network pull):**
   * Update `.gitignore` (`.sessions/`, `*.session`, `*.session-journal`), `requirements.txt` (`telethon`), `docs/ARCHITECTURE.md` (mark Farcaster as Audited & Rejected; document `TASK_08`), and `README.md`.
   * Implement `src/utils/telegram.py`, `src/ingestion/telegram_node_map.py`, and `tests/unit/test_telegram_node_map.py`.
   * Run `pytest -m synthetic` and full `pytest` (all 95 existing tests + new synthetic Telegram tests pass; data tests skip cleanly until the live pull runs).
   * Run `shasum -a 256 -c data/CHECKSUMS.sha256` — all 6 Phase 1A files remain `OK`.
   * **STOP and hand off to user** to run `--auth-only` and the live pull in PyCharm's interactive terminal.
2. **User runs live pull in PyCharm terminal:**
   * `python -m src.ingestion.telegram_node_map --auth-only`
   * `python -m src.ingestion.telegram_node_map`
   * `python -m src.ingestion.telegram_node_map --offline` (verifies deterministic offline rebuild)
   * `pytest` (confirms all synthetic + data tests pass)
3. Do **not** commit automatically until the Architect reviews `reports/telegram_discovery_audit.md`.